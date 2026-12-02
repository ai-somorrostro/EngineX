const porId = id => document.getElementById(id);
const campo = porId("pregunta");
const panel = porId("mensajes");
const estado = porId("estado");
const sesion = localStorage.getItem("enginex.sesion") || crypto.randomUUID();
localStorage.setItem("enginex.sesion", sesion);

const cocheVacio = () => ({marca: "", modelo: "", anio: null});
const chatVacio = () => ({
  titulo: "", mensajes: [], coche: cocheVacio(), pendiente: "", eligiendo: false, anterior: "", revision: 0,
});
let id = crypto.randomUUID();
let chat = chatVacio();
let ocupado = false;
let cochesCatalogo;

async function pedir(ruta, metodo = "GET", datos) {
  const r = await fetch(ruta, {
    method: metodo,
    headers: {"X-Chat-Session": sesion, "Content-Type": "application/json"},
    body: datos === undefined ? undefined : JSON.stringify(datos),
  });
  const cuerpo = r.status === 204 ? null : await r.json();
  if (!r.ok) {
    throw new Error(typeof cuerpo.detail === "string" ? cuerpo.detail : "No se pudo completar la consulta.");
  }
  return cuerpo;
}

function elemento(tipo, texto) {
  const nodo = document.createElement(tipo);
  if (texto) nodo.textContent = texto;
  return nodo;
}

function enlace(ruta, texto, prefijo) {
  if (typeof ruta !== "string" || !ruta.startsWith(prefijo)) return elemento("span", texto);
  const a = elemento("a", texto);
  a.href = ruta;
  a.target = "_blank";
  a.rel = "noopener";
  return a;
}

function mostrarTexto(destino, texto) {
  let lista;
  for (const linea of texto.split(/\n+/).filter(Boolean)) {
    const paso = linea.match(/^\s*(?:(\d+)[.)]|[-•])\s+(.+)/);
    if (!paso) {
      lista = null;
      destino.append(elemento("p", linea));
    } else {
      const tipo = paso[1] ? "ol" : "ul";
      if (lista?.localName !== tipo) {
        lista = elemento(tipo);
        if (paso[1]) lista.start = Number(paso[1]);
        destino.append(lista);
      }
      lista.append(elemento("li", paso[2]));
    }
  }
}

function mostrarMensaje(mensaje, activo) {
  const tarjeta = elemento("article");
  tarjeta.className = mensaje.rol;
  tarjeta.setAttribute("aria-label", mensaje.rol === "usuario" ? "Tú" : "Antonio Lobato");
  if (mensaje.rol === "usuario") tarjeta.append(elemento("p", mensaje.texto));
  else mostrarTexto(tarjeta, mensaje.texto);
  if (mensaje.coches?.length) {
    const lista = elemento("ol");
    for (const coche of mensaje.coches) {
      const potencia = coche.potencia == null ? "" : ` · ${coche.potencia} bhp`;
      lista.append(elemento("li", `${coche.marca} ${coche.modelo}${potencia}`));
    }
    tarjeta.append(lista);
  }
  if (mensaje.anios?.length && activo) {
    const opciones = elemento("div");
    opciones.className = "anios";
    for (const anio of mensaje.anios) {
      const boton = elemento("button", String(anio));
      boton.type = "button";
      boton.addEventListener("click", () => enviar(String(anio)));
      opciones.append(boton);
    }
    tarjeta.append(opciones);
  }
  if (mensaje.fuentes?.length) {
    const imagenes = elemento("div");
    imagenes.className = "imagenes";
    const lista = elemento("ul");
    lista.setAttribute("aria-label", "Fuentes consultadas");
    const vistas = new Set();
    for (const fuente of mensaje.fuentes) {
      const li = elemento("li");
      li.append(enlace(fuente.url, `${fuente.manual} · página ${fuente.pagina} del PDF`, "/manuales/"));
      lista.append(li);
      for (const url of fuente.imagenes || []) {
        if (!url.startsWith("/imagenes/") || vistas.has(url) || vistas.size >= 3) continue;
        vistas.add(url);
        const figura = elemento("figure");
        const imagen = elemento("img");
        imagen.src = url;
        imagen.alt = `Imagen del manual, página ${fuente.pagina}`;
        imagen.loading = "lazy";
        imagen.addEventListener("error", () => figura.remove());
        figura.append(imagen, elemento("figcaption", `Página ${fuente.pagina} del manual`));
        imagenes.append(figura);
      }
    }
    tarjeta.append(imagenes, lista);
  }
  if (mensaje.manual_url) {
    tarjeta.append(enlace(mensaje.manual_url, "Abrir el manual completo", "/manuales/"));
  }
  return tarjeta;
}

function mostrarChat() {
  panel.replaceChildren(...chat.mensajes.map((m, i) => mostrarMensaje(m, i === chat.mensajes.length - 1)));
  porId("borrar").hidden = !chat.revision;
  const vehiculo = [chat.coche.marca, chat.coche.modelo, chat.coche.anio].filter(Boolean).join(" · ");
  porId("vehiculo").textContent = vehiculo;
  porId("vehiculo").hidden = !vehiculo;
}

function aviso(texto = "", error = false) {
  estado.textContent = texto;
  estado.classList.toggle("error", error);
}

function seleccionar(chatId, datos) {
  id = chatId;
  chat = datos;
  campo.value = "";
  localStorage.setItem("enginex.activo", id);
  mostrarChat();
  panel.scrollTop = panel.scrollHeight;
}

async function listarChats() {
  const resultados = await pedir("/conversaciones");
  const lista = porId("chats");
  const desplazamiento = lista.scrollTop;
  lista.replaceChildren(...resultados.map(item => {
    const li = elemento("li");
    const boton = elemento("button", item.titulo || "Nuevo chat");
    boton.className = "secundario";
    boton.type = "button";
    if (item.id === id) boton.setAttribute("aria-current", "true");
    boton.addEventListener("click", () => operar(async () => {
      seleccionar(item.id, await pedir("/conversaciones/" + item.id));
      await listarChats();
    }));
    li.append(boton);
    return li;
  }));
  lista.scrollTop = desplazamiento;
}

async function operar(accion, mensaje = "") {
  if (ocupado) return;
  ocupado = true;
  for (const idControl of ["enviar", "nuevo", "borrar"]) porId(idControl).disabled = true;
  aviso(mensaje);
  try {
    await accion();
    aviso();
  } catch (error) {
    aviso(error.message, true);
  } finally {
    ocupado = false;
    for (const idControl of ["enviar", "nuevo", "borrar"]) porId(idControl).disabled = false;
  }
}

async function guardar(datos) {
  const r = await pedir("/conversaciones/" + id, "PUT", datos);
  seleccionar(id, r);
  await listarChats();
  campo.focus({preventScroll: true});
  requestAnimationFrame(() => {
    panel.scrollTop = panel.scrollHeight;
  });
}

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

function ubicarCoche(texto, coincidencia) {
  const inicio = coincidencia.index;
  const finModelo = inicio + coincidencia[0].length;
  const siguiente = texto.slice(finModelo);
  const anio = siguiente.match(/^[\s,·]+(?:(?:de(?:l año)?|from|year)\s+)?((?:19\d{2}|20\d{2}|2100)\b)/i);
  return {inicio, fin: finModelo + (anio?.[0].length || 0), anio: anio?.[1] || ""};
}

async function completarCoche(coche, texto) {
  const anterior = {...coche};
  const numero = texto.match(patronAnio);
  const nombre = texto.replace(patronAnio, "").trim()
    .replace(/\s+(?:de(?:l año)?|from|year)$/i, "")
    .replace(/^[\s,·]+|[\s,·.]+$/g, "");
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

async function contestar(siguiente, texto) {
  if (await esCatalogo(texto)) {
    const pregunta = texto.replace(/\baudis\b/gi, "Audi");
    const datos = await pedir("/catalogo?" + new URLSearchParams({pregunta}));
    return {texto: datos.mensaje, coches: datos.coches};
  }

  const coche = siguiente.coche;
  const sinAnio = sinAnioExplicito.test(texto);
  const mencionado = sinAnio || /^\d{4}$/.test(texto) ? null : await cocheMencionado(texto, coche.marca);
  if (mencionado) {
    const ultima = siguiente.ultima || siguiente.anterior;
    const marcaAnterior = coche.marca;
    const {marca, modelo, anio, fin} = mencionado;
    const esConsulta = esPregunta(texto) || /[\p{L}\p{N}]/u.test(texto.slice(fin));
    if (esConsulta) siguiente.pendiente = texto;
    const datos = [marca, modelo, anio].filter(Boolean).join(" ");
    if (await completarCoche(coche, datos)) {
      if (!esConsulta && !siguiente.pendiente && ultima) {
        const vehiculoAnterior = await cocheMencionado(ultima, marcaAnterior);
        const pregunta = vehiculoAnterior
          ? ultima.slice(0, vehiculoAnterior.inicio)
              .replace(/\b(?:de|del|en|para|in|on|for)\s+(?:(?:un|una|mi|el|la|a|an|my|the)\s+)?$/i, "")
              .trimEnd() + ultima.slice(vehiculoAnterior.fin)
          : ultima;
        siguiente.pendiente = pregunta.trim();
        siguiente.anterior = siguiente.contexto_ultima || "";
      } else {
        siguiente.anterior = "";
      }
    }
  } else if (siguiente.eligiendo && !esPregunta(texto)) {
    if (await completarCoche(coche, texto) && !/^\d{4}$/.test(texto)) siguiente.anterior = "";
  } else {
    siguiente.pendiente = texto;
  }

  if (!coche.marca || !coche.modelo || (coche.anio === null && !sinAnio)) {
    siguiente.eligiendo = true;
    return {texto: preguntarDatos(coche)};
  }
  siguiente.eligiendo = false;
  if (!siguiente.pendiente) {
    if (coche.anio === null) {
      const anios = await pedir("/chat/anios?" + new URLSearchParams({marca: coche.marca, modelo: coche.modelo}));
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
  const r = await pedir("/chat/respuesta", "POST", {pregunta, anterior: contexto, ...coche});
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

function enviar(texto) {
  texto = texto.trim();
  if (!texto) return;
  return operar(async () => {
    if (chat.mensajes.length > 298) throw new Error("Este chat alcanzó su límite. Abre uno nuevo para seguir.");
    const siguiente = structuredClone(chat);
    siguiente.titulo ||= texto.slice(0, 80);
    siguiente.mensajes.push({rol: "usuario", texto});
    panel.append(mostrarMensaje({rol: "usuario", texto}));
    panel.scrollTop = panel.scrollHeight;
    try {
      siguiente.mensajes.push({rol: "asistente", ...await contestar(siguiente, texto)});
      await guardar(siguiente);
    } catch (error) {
      mostrarChat();
      throw error;
    }
  }, "Preparando respuesta…");
}

porId("formulario").addEventListener("submit", evento => {
  evento.preventDefault();
  enviar(campo.value);
});
campo.addEventListener("keydown", evento => {
  if (evento.key === "Enter" && !evento.shiftKey && !evento.isComposing) {
    evento.preventDefault();
    porId("formulario").requestSubmit();
  }
});
porId("nuevo").addEventListener("click", () => operar(async () => {
  seleccionar(crypto.randomUUID(), chatVacio());
  await listarChats();
  campo.focus();
}));
porId("borrar").addEventListener("click", () => {
  if (ocupado || !confirm("¿Borrar esta conversación y sus mensajes?")) return;
  operar(async () => {
    await pedir("/conversaciones/" + id, "DELETE");
    seleccionar(crypto.randomUUID(), chatVacio());
    await listarChats();
  });
});

operar(async () => {
  const activo = localStorage.getItem("enginex.activo");
  const resultados = await pedir("/conversaciones");
  if (resultados.some(item => item.id === activo)) {
    seleccionar(activo, await pedir("/conversaciones/" + activo));
  }
  await listarChats();
});
