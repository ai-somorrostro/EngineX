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
        if (evento.fase) mostrarFase(evento.fase);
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

let cochesCatalogo;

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
  return (await marcasDisponibles()).some(nombre =>
    marca === nombre.toLowerCase() || marca === nombre.toLowerCase() + "s");
}

const patronAnio = /\b(?:19\d{2}|20\d{2}|2100)\b/;
const sinAnioExplicito = /^(?:no (?:lo )?s[eé]|sin a[nñ]o|i don.t know)$/i;

function esPregunta(texto) {
  return /[¿?]|^(?:(?:y|and)\s+)?(?:c[oó]mo|qu[eé]|cu[aá]ndo|d[oó]nde|cu[aá]l(?:es)?|cu[aá]nt[oa]s?|por qu[eé]|how|what|when|where|why|which)\b/i.test(texto);
}

async function obtenerCatalogo() {
  if (!cochesCatalogo) cochesCatalogo = (await pedir("/catalogo")).coches;
  return cochesCatalogo;
}

async function marcasDisponibles() {
  return [...new Set((await obtenerCatalogo()).map(coche => coche.marca))]
    .sort((a, b) => b.length - a.length);
}

const escaparPatron = texto => texto.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

function ubicarCoche(texto, coincidencia) {
  const inicio = coincidencia.index;
  const finModelo = inicio + coincidencia[0].length;
  const siguiente = texto.slice(finModelo);
  const anio = siguiente.match(/^[\s,·]+(?:(?:de(?:l año)?|from|year)\s+)?((?:19\d{2}|20\d{2}|2100)\b)/i);
  return {inicio, fin: finModelo + (anio?.[0].length || 0), anio: anio?.[1] || ""};
}

async function cocheMencionado(texto, marcaActiva) {
  const coches = await obtenerCatalogo();
  const soloModelo = !esPregunta(texto);
  const coincidencias = [];
  for (const {marca, modelo} of coches) {
    const patronModelo = modelo.split(/[-\s]+/).map(escaparPatron).join("[-\\s]*");
    const patron = new RegExp(
      `\\b${escaparPatron(marca)}[\\s,·-]+${patronModelo}(?![\\p{L}\\p{N}-])`, "giu",
    );
    for (const encontrada of texto.matchAll(patron)) {
      coincidencias.push({marca, modelo, ...ubicarCoche(texto, encontrada)});
    }
    if (marcaActiva.toLowerCase() !== marca.toLowerCase()) continue;
    if (soloModelo) {
      const abreviado = texto.match(new RegExp(`^${patronModelo}(?![\\p{L}\\p{N}-])`, "iu"));
      if (abreviado) {
        const ubicacion = ubicarCoche(texto, abreviado);
        if (!/[\p{L}\p{N}]/u.test(texto.slice(ubicacion.fin))) {
          coincidencias.push({marca, modelo, ...ubicacion});
        }
      }
    } else if (/[A-Z]/i.test(modelo) && /\d/.test(modelo)) {
      const abreviado = new RegExp(
        `(?<=\\b(?:en|para|de) (?:el |un |mi )?)${patronModelo}(?![\\p{L}\\p{N}-])`, "giu",
      );
      for (const encontrada of texto.matchAll(abreviado)) {
        coincidencias.push({marca, modelo, ...ubicarCoche(texto, encontrada)});
      }
    }
  }
  coincidencias.sort((a, b) => b.inicio - a.inicio || b.fin - a.fin);
  return coincidencias[0];
}

async function completarCoche(coche, texto) {
  const anterior = {...coche};
  const numero = texto.match(patronAnio);
  let nombre = texto.replace(patronAnio, "").trim()
    .replace(/\s+(?:de(?:l año)?|from|year)$/i, "")
    .replace(/^(?:(?:yo\s+)?(?:tengo|es|mi coche es|llevo|conduzco)|para|de)\s+(?:(?:un|una|el|la|mi)\s+)?/i, "")
    .replace(/^[-–—\s,·]+|[-–—\s,·.]+$/g, "");
  if (/\bmiata\b/i.test(nombre) && /\bmx[-\s]?5\b/i.test(nombre)) {
    nombre = "MX-5 MIATA";
  }
  const simplificado = nombre.toLocaleLowerCase("es");
  if (nombre && !sinAnioExplicito.test(nombre)) {
    const catalogo = await marcasDisponibles();
    const marca = catalogo.find(m => simplificado === m.toLowerCase() ||
      simplificado.startsWith(m.toLowerCase() + " ") || simplificado.startsWith(m.toLowerCase() + ","));
    if (marca || !coche.marca) {
      const fabricante = marca || nombre.split(/[\s,]+/)[0];
      coche.marca = fabricante;
      coche.modelo = nombre.slice(fabricante.length).replace(/^[\s,·]+/, "");
    } else {
      coche.modelo = nombre;
    }
  }
  const normalizar = valor => valor.toLowerCase().replace(/[-\s]/g, "");
  const mismoModelo = normalizar(anterior.marca) === normalizar(coche.marca)
    && normalizar(anterior.modelo).replace(/^mazda(?=3$)/, "") === normalizar(coche.modelo).replace(/^mazda(?=3$)/, "");
  if (!mismoModelo) coche.anio = null;
  if (numero) coche.anio = Number(numero[0]);
  return !mismoModelo || coche.anio !== anterior.anio;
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
    manual_url: r.manual_url,
  };
}

async function usarCocheMencionado(chat, texto, mencionado) {
  const {marca, modelo, anio, fin} = mencionado;
  const marcaAnterior = chat.coche.marca;
  const esConsulta = esPregunta(texto) || /[\p{L}\p{N}]/u.test(texto.slice(fin));
  if (esConsulta) chat.pendiente = texto;
  const datos = [marca, modelo, anio].filter(Boolean).join(" ");
  if (!await completarCoche(chat.coche, datos)) return;

  const ultima = chat.ultima || chat.anterior;
  if (esConsulta || chat.pendiente || !ultima) {
    chat.anterior = "";
    return;
  }
  // Al cambiar solo de coche se repite la última pregunta con el nuevo modelo.
  const previo = await cocheMencionado(ultima, marcaAnterior);
  let pregunta = ultima;
  if (previo) {
    const inicio = ultima.slice(0, previo.inicio)
      .replace(/\b(?:de|del|en|para|in|on|for)\s+(?:(?:un|una|mi|el|la|a|an|my|the)\s+)?$/i, "").trimEnd();
    pregunta = inicio + ultima.slice(previo.fin);
  }
  chat.pendiente = pregunta.trim();
  chat.anterior = chat.contexto_ultima || "";
}

export async function contestar(siguiente, texto, mostrarFase = () => {}) {
  if (await esCatalogo(texto)) {
    const pregunta = texto.replace(/\baudis\b/gi, "Audi");
    mostrarFase("buscando");
    const datos = await pedir("/catalogo?" + new URLSearchParams({pregunta}));
    return {texto: datos.mensaje, coches: datos.coches};
  }

  const coche = siguiente.coche;
  const anterior = {...coche};
  mostrarFase("pensando");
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
