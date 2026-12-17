export function nuevoId() {
  if (crypto.randomUUID) return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("");
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join("-");
}

const sesion = localStorage.getItem("enginex.sesion") || nuevoId();
localStorage.setItem("enginex.sesion", sesion);

export async function pedir(ruta, metodo = "GET", datos) {
  const respuesta = await fetch(`/api/chat${ruta}`, {
    method: metodo,
    headers: {"X-Chat-Session": sesion, "Content-Type": "application/json"},
    body: JSON.stringify(datos),
  });
  if (respuesta.status === 204) return null;
  const cuerpo = await respuesta.json().catch(() => ({}));
  if (!respuesta.ok) {
    throw new Error(typeof cuerpo.detail === "string" ? cuerpo.detail : "No se pudo completar la consulta.");
  }
  return cuerpo;
}

async function pedirRespuesta(datos, mostrarFase) {
  const respuesta = await fetch("/api/chat/respuesta/progreso", {
    method: "POST",
    headers: {"X-Chat-Session": sesion, "Content-Type": "application/json"},
    body: JSON.stringify(datos),
  });
  if (respuesta.status === 404 || respuesta.status === 405) {
    return pedir("/respuesta", "POST", datos);
  }
  if (!respuesta.ok || !respuesta.body) {
    const cuerpo = await respuesta.json().catch(() => ({}));
    throw new Error(typeof cuerpo.detail === "string" ? cuerpo.detail : "No se pudo completar la consulta.");
  }

  const lector = respuesta.body.pipeThrough(new TextDecoderStream()).getReader();
  let pendiente = "";
  try {
    while (true) {
      const {value, done} = await lector.read();
      if (done) break;
      pendiente += value;
      const lineas = pendiente.split("\n");
      pendiente = lineas.pop();
      for (const linea of lineas) {
        if (!linea) continue;
        const evento = JSON.parse(linea);
        if (evento.fase) mostrarFase(evento.fase, evento.detalle, evento.pensamiento);
        if (evento.error) throw new Error(evento.error);
        if (evento.resultado) return evento.resultado;
      }
    }
    throw new Error("Se interrumpió la respuesta del asistente.");
  } finally {
    await lector.cancel().catch(() => {});
    lector.releaseLock();
  }
}

const sinAnioExplicito = /^(?:no (?:lo )?s[eé]|sin a[nñ]o|i don.t know)$/i;

let marcasCatalogo;

async function esCatalogo(texto) {
  const frase = texto.toLowerCase().normalize("NFD").replace(/\p{M}/gu, "");
  const listar = /\b(?:lista(?:me|r|los|las)?|muestrame|catalogo|list|rank|top)\b/g;
  if (!listar.test(frase)) return false;
  if (/\b(?:coches|modelos|vehiculos|cars|models|vehicles|potencia|caballos|bhp|horsepower|hp|potentes)\b/.test(frase)) {
    return true;
  }
  const marca = frase.replace(listar, " ").replace(/\b(?:todos?|todas?|los|las|de|por favor)\b/g, " ")
    .replace(/[¿?¡!,.;:]/g, " ").trim().replace(/\s+/g, " ");
  if (!marca) return false;
  if (!marcasCatalogo) {
    const {coches} = await pedir("/catalogo");
    marcasCatalogo = new Set(coches.map(coche => coche.marca.toLowerCase()));
  }
  return marcasCatalogo.has(marca) || (marca.endsWith("s") && marcasCatalogo.has(marca.slice(0, -1)));
}

function preguntarDatos(coche) {
  if (!coche.marca) return "¿Qué marca, modelo y año tiene el coche? Por ejemplo, Mazda CX-30 de 2026.";
  if (!coche.modelo) return "¿Cuál es el modelo y el año?";
  return "¿De qué año es? Si no lo sabes, escribe «sin año» para ver los manuales disponibles.";
}

function respuestaDeManual(r) {
  const textos = {
    sin_manual: "No encontré un manual indexado para ese coche y año. Escribe otros datos del coche para volver a buscar.",
    sin_evidencia: "Encontré páginas del manual, pero no encontré en ellas una respuesta a tu pregunta.",
  };
  return {
    texto: textos[r.estado] || r.respuesta,
    fuentes: r.fuentes,
    recuperados: r.recuperados,
    manual_url: r.manual_url,
  };
}

export async function contestar(siguiente, texto, mostrarFase = () => {}) {
  const coche = siguiente.coche;
  const anterior = {...coche};
  mostrarFase("pensando", "Leyendo tu pregunta");
  if (await esCatalogo(texto)) {
    const pregunta = texto.replace(/\baudis\b/gi, "Audi");
    mostrarFase("buscando", "Buscando en el catálogo");
    const datos = await pedir("/catalogo?" + new URLSearchParams({pregunta}));
    return {texto: datos.mensaje, coches: datos.coches};
  }

  const info = await pedir("/interpretar", "POST", {
    mensaje: texto,
    marca: coche.marca || "",
    modelo: coche.modelo || "",
    anio: coche.anio ?? null,
  });

  coche.marca = info.marca || "";
  coche.modelo = info.modelo || "";
  coche.anio = info.anio ?? null;

  const norm = v => (v || "").toLowerCase().replace(/[-\s]/g, "");
  const cambioModelo = norm(anterior.marca) !== norm(coche.marca) || norm(anterior.modelo) !== norm(coche.modelo);
  if (cambioModelo) siguiente.anterior = "";

  if (info.es_pregunta) {
    siguiente.pendiente = texto;
  } else if (cambioModelo && !siguiente.pendiente && siguiente.ultima) {
    siguiente.pendiente = siguiente.ultima;
    siguiente.anterior = siguiente.contexto_ultima || "";
  }

  const sinAnio = info.sin_anio || sinAnioExplicito.test(texto);
  if (!coche.marca || !coche.modelo || (coche.anio === null && !sinAnio)) {
    siguiente.eligiendo = true;
    return {texto: preguntarDatos(coche)};
  }
  siguiente.eligiendo = false;
  if (!siguiente.pendiente) {
    if (coche.anio === null) {
      mostrarFase("buscando", `Buscando información del ${coche.marca} ${coche.modelo}`);
      const anios = await pedir("/anios?" + new URLSearchParams({marca: coche.marca, modelo: coche.modelo}));
      if (anios.length !== 1) {
        siguiente.eligiendo = true;
        return anios.length
          ? {texto: "Hay manuales de varios años. ¿Cuál es el tuyo?", anios}
          : {texto: "Indica el año del coche. No encontré años disponibles en el índice para ese modelo."};
      }
      coche.anio = anios[0];
    }
    return {texto: "¿Qué quieres consultar sobre este coche?"};
  }

  const pregunta = siguiente.pendiente;
  const seguimiento = /^(?:and\b|y\b|¿y\b|what about\b)/i.test(pregunta);
  const contexto = seguimiento ? siguiente.anterior : "";
  const etiquetaCoche = [coche.marca, coche.modelo].filter(Boolean).join(" ");
  mostrarFase("buscando", etiquetaCoche ? `Buscando información del ${etiquetaCoche}` : "Buscando información");
  const r = await pedirRespuesta({pregunta, anterior: contexto, ...coche}, mostrarFase);
  if (r.estado === "elegir_anio") {
    siguiente.eligiendo = true;
    return {texto: "Hay manuales de varios años. ¿Cuál es el tuyo?", anios: r.anios};
  }
  if (r.estado === "sin_manual") {
    siguiente.eligiendo = true;
    return respuestaDeManual(r);
  }
  coche.anio = r.anio;
  siguiente.ultima = pregunta;
  siguiente.contexto_ultima = contexto;
  if (!seguimiento || !siguiente.anterior) siguiente.anterior = pregunta;
  siguiente.pendiente = "";
  return respuestaDeManual(r);
}
