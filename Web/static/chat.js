import {contestar, nuevoId, pedir} from "./conversacion.js";
import {cocheDePagina, modeloSinMarca} from "./vehiculo.js";

const porId = id => document.getElementById(id);
const fotosCocheCache = new Map();
let consultaFotoId = 0;

window.addEventListener("pagehide", () => {
  const abrirBtn = porId("asistente-abrir");
  const panel = porId("asistente-panel");
  if (panel && (!abrirBtn || !panel.hidden)) navigator.sendBeacon?.("/api/chat/descargar");
});

function actualizarCargaModelo(estado) {
  const carga = porId("asistente-carga");
  if (carga) carga.hidden = !estado || Boolean(estado.cargado);
}

if (!window.__enginexCargaModeloEscucha) {
  window.__enginexCargaModeloEscucha = true;
  window.addEventListener("enginex:modelo-estado", evento => actualizarCargaModelo(evento.detail));
}

export function inicializarAsistente() {
  actualizarCargaModelo(window.__enginexModeloEstado);
  const raiz = porId("asistente-raiz");
  if (!raiz || raiz.dataset.iniciado) return;
  raiz.dataset.iniciado = "1";

  const lanzadores = porId("asistente-lanzadores");
  const abrirBtn = porId("asistente-abrir");
  const panel = porId("asistente-panel");
  const ampliarBtn = porId("asistente-ampliar");
  const cerrarBtn = porId("asistente-cerrar");
  const historialBtn = porId("asistente-historial-btn");
  const historialNav = porId("asistente-historial");
  const listaChats = porId("asistente-chats");
  const campo = porId("asistente-pregunta");
  const mensajesPanel = porId("asistente-mensajes");
  const estado = porId("asistente-estado");
  const formulario = porId("asistente-formulario");
  const borrar = porId("asistente-borrar");
  const nuevo = porId("asistente-nuevo");
  const cocheFotoContenedor = porId("asistente-coche-foto");
  const cocheFotoImg = porId("asistente-coche-img");
  const controles = [porId("asistente-enviar"), nuevo, borrar, historialBtn].filter(Boolean);

  let cochePagina = cocheDePagina(raiz.dataset);
  const presentador = raiz.querySelector(".asistente-presentador, .asistente-avatar");
  const presentadorImg = presentador?.querySelector("img");
  const leerFotos = attr => {
    try {
      return JSON.parse(presentador?.dataset[attr] || "[]");
    } catch {
      return [];
    }
  };
  const imagenesQuieto = leerFotos("quieto");
  const imagenesPensando = leerFotos("pensando");
  const imagenesHablando = leerFotos("hablando");
const chatVacio = () => ({
  titulo: "",
  mensajes: [],
  coche: cochePagina.marca && cochePagina.modelo ? {...cochePagina} : {marca: "", modelo: "", anio: null},
  pendiente: "",
  eligiendo: false,
  anterior: "",
  revision: 0,
});

let id = nuevoId();
let chat = chatVacio();
let ocupado = false;
let iniciado = false;

function elemento(tipo, texto, clase = "") {
  const nodo = document.createElement(tipo);
  if (clase) nodo.className = clase;
  if (texto) nodo.textContent = texto;
  return nodo;
}

function iconoPdf() {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", "icono-pdf");
  svg.setAttribute("width", "24");
  svg.setAttribute("height", "24");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("fill", "none");

  const hoja = document.createElementNS(ns, "path");
  hoja.setAttribute("d", "M14.5 2.5H7A2.5 2.5 0 0 0 4.5 5v14A2.5 2.5 0 0 0 7 21.5h10a2.5 2.5 0 0 0 2.5-2.5V7.5l-5-5Z");
  hoja.setAttribute("fill", "currentColor");
  hoja.setAttribute("fill-opacity", "0.1");
  hoja.setAttribute("stroke", "currentColor");
  hoja.setAttribute("stroke-width", "1.75");
  hoja.setAttribute("stroke-linejoin", "round");

  const doblez = document.createElementNS(ns, "path");
  doblez.setAttribute("d", "M14.5 2.5v5h5");
  doblez.setAttribute("stroke", "currentColor");
  doblez.setAttribute("stroke-width", "1.75");
  doblez.setAttribute("stroke-linecap", "round");
  doblez.setAttribute("stroke-linejoin", "round");

  const trazo = document.createElementNS(ns, "path");
  trazo.setAttribute("d", "M8.5 14.5c1.5-3.2 2.4-5 2.8-5s.3 1.8-.3 3.7c-.6 1.8 2.2 2.2 4.5 1.3 1.2-.5 1.3-1.3.2-1.5-1.5-.3-5.2.9-7.2 2.4");
  trazo.setAttribute("stroke", "currentColor");
  trazo.setAttribute("stroke-width", "1.65");
  trazo.setAttribute("stroke-linecap", "round");
  trazo.setAttribute("stroke-linejoin", "round");

  svg.append(hoja, doblez, trazo);
  return svg;
}

function enlace(ruta, texto, prefijo, icono = null) {
  if (typeof ruta !== "string" || !ruta.startsWith(prefijo)) return elemento("span", texto);
  const a = elemento("a", icono ? "" : texto);
  if (icono) {
    a.append(icono);
    if (texto) a.append(elemento("span", texto));
  }
  a.href = ruta;
  a.target = "_blank";
  a.rel = "noopener";
  return a;
}

function mostrarTexto(destino, texto, figurasCache = null) {
  let lista;
  for (const linea of texto.split(/\n+/).filter(Boolean)) {
    const imgMatch = linea.trim().match(/^\[\[IMG:(\/imagenes\/[^\]]+)\]\]$/);
    if (imgMatch) {
      lista = null;
      let figura = figurasCache?.get(imgMatch[1]);
      if (!figura) {
        figura = elemento("figure", "", "asistente-imagen-inline");
        const imagen = elemento("img");
        imagen.src = imgMatch[1];
        imagen.alt = "Imagen del manual";
        imagen.loading = "lazy";
        imagen.addEventListener("error", () => figura.remove());
        figura.append(imagen);
        figurasCache?.set(imgMatch[1], figura);
      }
      destino.append(figura);
      continue;
    }
    const paso = linea.match(/^\s*(?:(\d+)[.)]|[-•])\s+(.+)/);
    if (!paso) {
      lista = null;
      destino.append(elemento("p", linea));
      continue;
    }
    const tipo = paso[1] ? "ol" : "ul";
    if (lista?.localName !== tipo) {
      lista = elemento(tipo);
      if (paso[1]) lista.start = Number(paso[1]);
      destino.append(lista);
    }
    lista.append(elemento("li", paso[2]));
  }
}

function mostrarFuentes(tarjeta, fuentes) {
  const lista = elemento("ul", "", "asistente-fuentes");
  lista.setAttribute("aria-label", "Fuentes consultadas");
  for (const fuente of fuentes) {
    const li = elemento("li");
    const etiqueta = `${fuente.manual}, página ${fuente.pagina} en PDF`;
    const textoPag = fuente.pagina != null ? `p. ${fuente.pagina}` : "PDF";
    const tieneUrl = typeof fuente.url === "string" && fuente.url.startsWith("/manuales/");
    const nodo = tieneUrl
      ? enlace(fuente.url, textoPag, "/manuales/", iconoPdf())
      : (() => {
          const span = elemento("span", "", "asistente-fuente-etiqueta");
          span.append(iconoPdf(), elemento("span", textoPag));
          return span;
        })();
    nodo.setAttribute("aria-label", tieneUrl ? `${etiqueta} (abre en otra pestaña)` : etiqueta);
    nodo.title = etiqueta;
    li.append(nodo);
    lista.append(li);
  }
  const bloque = elemento("div", "", "asistente-fuentes-bloque");
  bloque.append(elemento("span", "Fuentes:", "asistente-fuentes-titulo"), lista);
  tarjeta.append(bloque);
}

function mostrarEvidencias(tarjeta, mensaje) {
  const fuentes = mensaje.recuperados?.length ? mensaje.recuperados : mensaje.fuentes;
  if (!fuentes?.length || !fuentes.some(fuente => fuente.fragmento)) return;
  const panel = elemento("details");
  panel.append(elemento("summary", "Ver evidencias del manual"));
  panel.append(elemento("p",
    "Las marcas [F1], [F2]… indican qué fragmento se cita. " +
    "La puntuación ordena los resultados de esta búsqueda. No es un porcentaje de certeza."));
  for (const fuente of fuentes) {
    if (!fuente.fragmento) continue;
    const bloque = elemento("details");
    const numero = fuente.numero == null ? "" : `[F${fuente.numero}] · `;
    const estado = fuente.numero == null ? "" : fuente.citada ? " · citada" : " · recuperada";
    const puntuacion = Number.isFinite(fuente.puntuacion)
      ? ` · puntuación ${fuente.puntuacion.toFixed(3)}` : "";
    bloque.append(elemento("summary",
      `${numero}${fuente.manual} · p. ${fuente.pagina}${estado}${puntuacion}`));
    bloque.append(elemento("blockquote", fuente.fragmento));
    if (fuente.url?.startsWith("/manuales/")) {
      bloque.append(enlace(fuente.url, "Comprobar en el PDF", "/manuales/", iconoPdf()));
    }
    panel.append(bloque);
  }
  tarjeta.append(panel);
}

function mostrarExtrasMensaje(tarjeta, mensaje, activo) {
  if (mensaje.coches?.length) {
    const lista = elemento("ol");
    for (const coche of mensaje.coches) {
      const potencia = coche.potencia == null ? "" : ` · ${coche.potencia} bhp`;
      lista.append(elemento("li", `${coche.marca} ${coche.modelo}${potencia}`));
    }
    tarjeta.append(lista);
  }

  if (mensaje.anios?.length && activo) {
    const opciones = elemento("div", "", "asistente-anios");
    for (const anio of mensaje.anios) {
      const boton = elemento("button", String(anio));
      boton.type = "button";
      boton.addEventListener("click", () => enviar(String(anio)));
      opciones.append(boton);
    }
    tarjeta.append(opciones);
  }

  if (mensaje.fuentes?.length) mostrarFuentes(tarjeta, mensaje.fuentes);
  mostrarEvidencias(tarjeta, mensaje);

  if (mensaje.manual_url) {
    const link = enlace(mensaje.manual_url, "Abrir el manual completo", "/manuales/", iconoPdf());
    link.classList.add("asistente-manual");
    tarjeta.append(link);
  }
}

function mostrarMensaje(mensaje, activo) {
  const tarjeta = elemento("article", "", `asistente-mensaje ${mensaje.rol}`);
  tarjeta.setAttribute("aria-label", mensaje.rol === "usuario" ? "Tú" : "Antonio Lobato");
  if (mensaje.rol === "usuario") tarjeta.append(elemento("p", mensaje.texto));
  else mostrarTexto(tarjeta, mensaje.texto);
  mostrarExtrasMensaje(tarjeta, mensaje, activo);
  return tarjeta;
}

function mostrarBienvenida() {
  const bloque = elemento("div", "", "asistente-bienvenida");
  const ctx = chat.coche;
  bloque.append(elemento("p", ctx.modelo
    ? `¿Qué quieres consultar sobre el ${ctx.marca} ${ctx.modelo}${ctx.anio ? ` de ${ctx.anio}` : ""}?`
    : "Dime el modelo y el año de tu coche. ¿Qué quieres consultar en el manual?"));

  const sugerencias = elemento("div", "", "asistente-sugerencias");
  const ejemplos = ctx.modelo
    ? ["¿Qué indica el testigo del TPMS?", "¿Qué aceite de motor necesita?"]
    : ["Muéstrame los modelos de Mazda", "¿Qué indica el testigo del TPMS?"];
  for (const texto of ejemplos) {
    const boton = elemento("button", texto, "asistente-sugerencia");
    boton.type = "button";
    boton.addEventListener("click", () => enviar(texto));
    sugerencias.append(boton);
  }
  bloque.append(sugerencias);
  return bloque;
}

function mostrarFotoCoche(url, coche) {
  if (!cocheFotoContenedor || !cocheFotoImg) return;
  if (!url) {
    cocheFotoContenedor.hidden = true;
    cocheFotoImg.removeAttribute("src");
    cocheFotoImg.alt = "";
    return;
  }
  cocheFotoImg.src = url;
  cocheFotoImg.alt = [coche.marca, coche.modelo, coche.anio].filter(Boolean).join(" ");
  cocheFotoContenedor.hidden = false;
}

async function actualizarFotoCoche(coche) {
  if (!cocheFotoContenedor || !cocheFotoImg) return;
  const turno = ++consultaFotoId;
  if (!coche.marca || !coche.modelo) {
    mostrarFotoCoche(null, coche);
    return;
  }
  if (
    raiz.dataset.foto
    && coche.marca === cochePagina.marca
    && coche.modelo === cochePagina.modelo
    && (coche.anio || null) === (cochePagina.anio || null)
  ) {
    mostrarFotoCoche(raiz.dataset.foto, coche);
    return;
  }
  const clave = `${coche.marca}|${coche.modelo}|${coche.anio || ""}`;
  if (fotosCocheCache.has(clave)) {
    mostrarFotoCoche(fotosCocheCache.get(clave), coche);
    return;
  }
  try {
    const parametros = new URLSearchParams({marca: coche.marca, modelo: coche.modelo});
    if (coche.anio) parametros.set("anio", coche.anio);
    const resp = await fetch(`/api/coche/foto?${parametros}`);
    const datos = resp.ok ? await resp.json() : {foto: null};
    const url = datos.foto || null;
    fotosCocheCache.set(clave, url);
    if (turno === consultaFotoId) mostrarFotoCoche(url, coche);
  } catch {
    if (turno === consultaFotoId) mostrarFotoCoche(null, coche);
  }
}

function actualizarCabecera() {
  if (borrar) borrar.hidden = !chat.revision;
  const vehiculo = [chat.coche.marca, chat.coche.modelo, chat.coche.anio].filter(Boolean).join(" · ");
  const etiquetaVehiculo = porId("asistente-vehiculo");
  if (etiquetaVehiculo) {
    etiquetaVehiculo.textContent = vehiculo;
    etiquetaVehiculo.hidden = !vehiculo;
  }
  const coche = chat.coche.marca && chat.coche.modelo ? chat.coche : cochePagina;
  actualizarFotoCoche(coche);
  let consulta = "";
  if (coche.marca && coche.modelo) {
    const parametros = new URLSearchParams();
    parametros.set("marca", coche.marca);
    parametros.set("modelo", coche.modelo);
    if (coche.anio) parametros.set("anio", coche.anio);
    consulta = `?${parametros}`;
  }
  for (const enlace of raiz.querySelectorAll(".videollamada-abrir")) {
    enlace.href = "/videollamada" + consulta;
  }
  if (ampliarBtn) ampliarBtn.href = "/asistente" + (chat.revision ? "" : consulta);
}

function mostrarChat() {
  if (chat.mensajes.length) {
    mensajesPanel.replaceChildren(...chat.mensajes.map((m, i) => mostrarMensaje(m, i === chat.mensajes.length - 1)));
  } else {
    mensajesPanel.replaceChildren(mostrarBienvenida());
  }
  actualizarCabecera();
}

function aviso(texto = "", error = false) {
  estado.textContent = texto;
  estado.classList.toggle("error", error);
}

function seleccionar(chatId, datos) {
  id = chatId;
  chat = datos;
  chat.coche.modelo = modeloSinMarca(chat.coche.marca, chat.coche.modelo);
  campo.value = "";
  localStorage.setItem("enginex.activo", id);
  mostrarChat();
  mensajesPanel.scrollTop = mensajesPanel.scrollHeight;
}

function toggleHistorial(forzar) {
  if (!historialBtn || !historialNav) return;
  const abierto = forzar ?? historialBtn.getAttribute("aria-expanded") !== "true";
  if (abrirBtn) historialNav.hidden = !abierto;
  historialBtn.setAttribute("aria-expanded", String(abierto));
}

async function listarChats(resultados) {
  if (!listaChats) return;
  resultados ??= await pedir("/conversaciones");
  if (!resultados.length) {
    listaChats.replaceChildren(elemento("li", "Aún no tienes conversaciones guardadas.", "asistente-historial-vacio"));
    return;
  }
  listaChats.replaceChildren(...resultados.map(item => {
    const li = elemento("li");
    const boton = elemento("button", item.titulo || "Nuevo chat");
    boton.type = "button";
    if (item.id === id) boton.setAttribute("aria-current", "true");
    boton.addEventListener("click", () => operar(async () => {
      seleccionar(item.id, await pedir("/conversaciones/" + item.id));
      toggleHistorial(false);
      await listarChats();
    }));
    li.append(boton);
    return li;
  }));
}

async function operar(accion, mensaje = "") {
  if (ocupado) return;
  ocupado = true;
  for (const control of controles) control.disabled = true;
  aviso(mensaje);
  try {
    await accion();
    aviso();
  } catch (error) {
    aviso(error.message, true);
  } finally {
    ocupado = false;
    for (const control of controles) control.disabled = false;
  }
}

function mostrarEscribiendo(enLinea = false) {
  const clase = enLinea
    ? "asistente-mensaje asistente asistente-progreso"
    : "asistente-mensaje asistente-escribiendo";
  const tarjeta = elemento("article", "", clase);
  tarjeta.setAttribute("role", "status");
  if (enLinea) tarjeta.setAttribute("aria-label", "Antonio Lobato");

  const cabecera = elemento("div", "", "asistente-progreso-cabecera");
  const etiqueta = elemento("span", "Leyendo tu pregunta");
  const puntos = elemento("span", "", "escribiendo-puntos");
  puntos.setAttribute("aria-hidden", "true");
  puntos.append(elemento("span"), elemento("span"), elemento("span"));
  cabecera.append(etiqueta, puntos);

  const pensamientoNodo = elemento("p", "", "asistente-pensamiento");
  pensamientoNodo.hidden = true;

  tarjeta.append(cabecera, pensamientoNodo);
  return {tarjeta, etiqueta, pensamientoNodo};
}

const etiquetasFase = {
  pensando: "Pensando",
  buscando: "Buscando información",
  generando: "Escribiendo",
};

const esperar = ms => new Promise(resolver => setTimeout(resolver, ms));

async function escribirProgresivamente(tarjeta, mensaje, activo, alActualizar = null) {
  const texto = mensaje.texto || "";
  if (!texto || window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    mostrarTexto(tarjeta, texto);
    mostrarExtrasMensaje(tarjeta, mensaje, activo);
    alActualizar?.();
    return;
  }
  const tokens = texto.match(/\[\[IMG:\/imagenes\/[^\]]+\]\]|\S+\s*|\s+/g) || [texto];
  const paso = Math.max(1, Math.ceil(tokens.length / 110));
  const figurasCache = new Map();
  let parcial = "";
  for (let i = 0; i < tokens.length; i += paso) {
    parcial += tokens.slice(i, i + paso).join("");
    tarjeta.replaceChildren();
    mostrarTexto(tarjeta, parcial, figurasCache);
    if (tarjeta.classList.contains("asistente-bocadillo-activo")) {
      tarjeta.scrollTop = tarjeta.scrollHeight;
    } else {
      mensajesPanel.scrollTop = mensajesPanel.scrollHeight;
    }
    alActualizar?.();
    await esperar(22);
  }
  mostrarExtrasMensaje(tarjeta, mensaje, activo);
  if (tarjeta.classList.contains("asistente-bocadillo-activo")) {
    tarjeta.scrollTop = tarjeta.scrollHeight;
  } else {
    mensajesPanel.scrollTop = mensajesPanel.scrollHeight;
  }
  alActualizar?.();
}

const fotosPorFase = {
  quieto: imagenesQuieto[0],
  pensando: imagenesPensando.find(ruta => ruta.endsWith("/lobato-pensando3.webp")),
  buscando: imagenesPensando.find(ruta => ruta.endsWith("/lobato-pensando1.webp")),
  generando: imagenesPensando.find(ruta => ruta.endsWith("/lobato-pensando2.webp")),
  escribiendo: imagenesHablando[0] || imagenesPensando.find(ruta => ruta.endsWith("/lobato-pensando2.webp")),
};

function mostrarFase(fase) {
  const foto = fotosPorFase[fase] || fotosPorFase.quieto;
  if (!presentador || !presentadorImg || !foto || presentadorImg.getAttribute("src") === foto) return;
  presentador.querySelectorAll(".asistente-presentador-saliente").forEach(el => el.remove());

  if (
    presentador.classList.contains("asistente-presentador")
    && presentadorImg.animate
    && !window.matchMedia("(prefers-reduced-motion: reduce)").matches
  ) {
    const anterior = presentadorImg.cloneNode();
    anterior.classList.add("asistente-presentador-saliente");
    anterior.setAttribute("aria-hidden", "true");
    presentador.append(anterior);
    presentadorImg.src = foto;
    const animacion = anterior.animate(
      [{opacity: 1}, {opacity: 0}],
      {duration: 240, easing: "ease-out", fill: "forwards"}
    );
    animacion.finished.catch(() => {}).finally(() => anterior.remove());
    return;
  }

  presentadorImg.src = foto;
}

function enviar(texto) {
  texto = texto.trim();
  if (!texto || ocupado) return;
  return operar(async () => {
    if (chat.mensajes.length > 298) throw new Error("Este chat alcanzó su límite. Abre uno nuevo para seguir.");
    campo.value = "";
    const siguiente = structuredClone(chat);
    siguiente.titulo ||= texto.slice(0, 80);
    const pregunta = {rol: "usuario", texto};
    siguiente.mensajes.push(pregunta);
    if (!chat.mensajes.length) mensajesPanel.replaceChildren();

    const enPagina = !abrirBtn && presentador?.classList.contains("asistente-presentador");
    const {tarjeta: escribiendo, etiqueta, pensamientoNodo} = mostrarEscribiendo(enPagina);
    const actualizarFase = (fase, detalle, pensamiento = "") => {
      const faseProgreso = fase === "escribiendo" ? "generando" : fase;
      mostrarFase(faseProgreso);
      const textoFase = detalle || etiquetasFase[faseProgreso];
      if (textoFase && etiqueta.textContent !== textoFase) {
        etiqueta.textContent = textoFase;
      }
      if (pensamiento) {
        pensamientoNodo.textContent = pensamiento;
        pensamientoNodo.hidden = false;
      } else if (fase === "buscando") {
        pensamientoNodo.hidden = true;
      }
      mensajesPanel.scrollTop = mensajesPanel.scrollHeight;
    };

    mensajesPanel.append(mostrarMensaje(pregunta, false), escribiendo);
    mensajesPanel.scrollTop = mensajesPanel.scrollHeight;
    try {
      const respuesta = {rol: "asistente", ...await contestar(siguiente, texto, actualizarFase)};
      siguiente.mensajes.push(respuesta);
      let tarjeta = escribiendo;
      if (enPagina) {
        tarjeta.classList.remove("asistente-progreso");
        tarjeta.removeAttribute("role");
        tarjeta.replaceChildren();
      } else {
        tarjeta = elemento("article", "", "asistente-mensaje asistente");
        tarjeta.setAttribute("aria-label", "Antonio Lobato");
        escribiendo.before(tarjeta);
        escribiendo.remove();
      }
      mostrarFase("escribiendo");
      await escribirProgresivamente(tarjeta, respuesta, true);
      mostrarFase("quieto");
      seleccionar(id, await pedir("/conversaciones/" + id, "PUT", siguiente));
      await listarChats();
      if (!panel.hidden) campo.focus({preventScroll: true});
    } catch (error) {
      mostrarChat();
      throw error;
    } finally {
      mostrarFase("quieto");
      if (escribiendo.classList.contains("asistente-escribiendo") || escribiendo.classList.contains("asistente-progreso")) {
        escribiendo.remove();
      }
    }
  });
}

function iniciarConversaciones() {
  fetch("/api/chat/cargar", {method: "POST"}).catch(() => {});
  if (iniciado || ocupado) return;
  mostrarChat();
  operar(async () => {
    const activo = localStorage.getItem("enginex.activo");
    const resultados = await pedir("/conversaciones");
    if (resultados.some(item => item.id === activo)) {
      seleccionar(activo, await pedir("/conversaciones/" + activo));
    }
    await listarChats(resultados);
    iniciado = true;
  });
}

function abrirPanel() {
  panel.hidden = false;
  lanzadores.hidden = true;
  abrirBtn.setAttribute("aria-expanded", "true");
  sessionStorage.setItem("enginex.chat.abierto", "1");
  iniciarConversaciones();
  campo.focus();
}

function cerrarPanel() {
  panel.hidden = true;
  lanzadores.hidden = false;
  abrirBtn.setAttribute("aria-expanded", "false");
  sessionStorage.removeItem("enginex.chat.abierto");
  abrirBtn.focus();
}

if (abrirBtn) {
  abrirBtn.addEventListener("click", abrirPanel);
  cerrarBtn?.addEventListener("click", cerrarPanel);
  ampliarBtn?.addEventListener("click", evento => {
    if (evento.metaKey || evento.ctrlKey || evento.shiftKey || evento.altKey || evento.button !== 0) return;
    evento.preventDefault();
    const destino = ampliarBtn.href;
    if (window.enginexNavegar) {
      window.enginexNavegar(destino, {desdeAsistente: true});
      return;
    }
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      location.href = destino;
      return;
    }
    panel.classList.add("ampliando");
    setTimeout(() => {
      location.href = destino;
    }, 230);
  });
  panel.addEventListener("keydown", evento => {
    if (evento.key === "Escape") cerrarPanel();
  });
}
historialBtn?.addEventListener("click", () => toggleHistorial());

formulario.addEventListener("submit", evento => {
  evento.preventDefault();
  enviar(campo.value);
});
campo.addEventListener("keydown", evento => {
  if (evento.key === "Enter" && !evento.shiftKey && !evento.isComposing) {
    evento.preventDefault();
    formulario.requestSubmit();
  }
});
nuevo.addEventListener("click", () => operar(async () => {
  seleccionar(nuevoId(), chatVacio());
  toggleHistorial(false);
  await listarChats();
  campo.focus();
}));
function confirmarBorradoChat() {
  const dialogo = porId("asistente-dialogo-borrar");
  if (!dialogo?.showModal) {
    return Promise.resolve(confirm("¿Borrar esta conversación y sus mensajes?"));
  }
  return new Promise(resolver => {
    const cancelarBtn = porId("asistente-dialogo-cancelar");
    const confirmarBtn = porId("asistente-dialogo-confirmar");
    const cerrar = confirmado => {
      dialogo.removeEventListener("close", alCerrar);
      dialogo.removeEventListener("click", alClicFondo);
      cancelarBtn?.removeEventListener("click", alCancelar);
      confirmarBtn?.removeEventListener("click", alConfirmar);
      resolver(confirmado);
    };
    const alCerrar = () => cerrar(dialogo.returnValue === "confirmar");
    const alCancelar = () => dialogo.close("cancelar");
    const alConfirmar = () => dialogo.close("confirmar");
    const alClicFondo = evento => {
      if (evento.target === dialogo) dialogo.close("cancelar");
    };
    dialogo.addEventListener("close", alCerrar);
    dialogo.addEventListener("click", alClicFondo);
    cancelarBtn?.addEventListener("click", alCancelar);
    confirmarBtn?.addEventListener("click", alConfirmar);
    dialogo.returnValue = "cancelar";
    dialogo.showModal();
    cancelarBtn?.focus({preventScroll: true});
  });
}

function desintegrarConversacion() {
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    return Promise.resolve();
  }
  const panelRect = panel.getBoundingClientRect();
  const mensajesRect = mensajesPanel.getBoundingClientRect();
  const visibles = Array.from(mensajesPanel.querySelectorAll(".asistente-mensaje, .asistente-bienvenida"))
    .filter(el => {
      const r = el.getBoundingClientRect();
      return r.bottom > mensajesRect.top && r.top < mensajesRect.bottom;
    });
  if (!visibles.length) return Promise.resolve();

  const canvas = document.createElement("canvas");
  canvas.className = "asistente-polvo-canvas";
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = Math.max(1, Math.round(panelRect.width * dpr));
  canvas.height = Math.max(1, Math.round(panelRect.height * dpr));
  const ctx = canvas.getContext("2d");
  if (!ctx) return Promise.resolve();
  ctx.scale(dpr, dpr);
  panel.append(canvas);

  const particulas = [];
  const paletaUsuario = ["#100f0f", "#24211f", "#494441", "#8d8882"];
  const paletaAsistente = ["#f3f1ec", "#dad6ce", "#b7b2aa", "#5d5954", "#b2261b"];

  visibles.forEach((el, indice) => {
    const r = el.getBoundingClientRect();
    const top = Math.max(r.top, mensajesRect.top);
    const bottom = Math.min(r.bottom, mensajesRect.bottom);
    const alto = Math.max(1, bottom - top);
    const ancho = Math.max(1, r.width);
    const esUsuario = el.classList.contains("usuario");
    const paleta = esUsuario ? paletaUsuario : paletaAsistente;
    const cantidad = Math.min(420, Math.max(110, Math.round((ancho * alto) / 145)));
    const desfaseBase = indice * 55;

    el.animate(
      [
        {opacity: 1, filter: "blur(0px)", transform: "translate(0, 0)"},
        {opacity: 0, filter: "blur(5px)", transform: "translate(22px, -16px)"},
      ],
      {duration: 560, delay: desfaseBase, easing: "cubic-bezier(0.4, 0, 1, 1)", fill: "forwards"}
    );

    for (let i = 0; i < cantidad; i++) {
      const fx = Math.random();
      const fy = Math.random();
      const x = r.left - panelRect.left + fx * ancho;
      const y = top - panelRect.top + fy * alto;
      const angulo = -0.35 + (Math.random() - 0.5) * 0.85;
      const velocidad = 0.7 + Math.random() * 2.1;
      particulas.push({
        x,
        y,
        vx: Math.cos(angulo) * velocidad + 0.55,
        vy: Math.sin(angulo) * velocidad - 0.45,
        radio: 1 + Math.random() * 2.4,
        color: paleta[Math.floor(Math.random() * paleta.length)],
        delay: desfaseBase + fx * 340 + Math.random() * 90,
        vida: 640 + Math.random() * 380,
      });
    }
  });

  return new Promise(resolver => {
    const inicio = performance.now();
    const cuadro = ahora => {
      const transcurrido = ahora - inicio;
      ctx.clearRect(0, 0, panelRect.width, panelRect.height);
      let activas = 0;

      for (const p of particulas) {
        const edad = transcurrido - p.delay;
        if (edad < 0) {
          activas++;
          continue;
        }
        const t = edad / p.vida;
        if (t >= 1) continue;
        activas++;
        p.x += p.vx;
        p.y += p.vy;
        p.vx *= 1.015;
        p.vy -= 0.025;
        ctx.globalAlpha = Math.max(0, 1 - t * t);
        ctx.fillStyle = p.color;
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.radio * (1 - t * 0.45), 0, Math.PI * 2);
        ctx.fill();
      }

      if (activas > 0 && transcurrido < 1600) {
        requestAnimationFrame(cuadro);
      } else {
        canvas.remove();
        resolver();
      }
    };
    requestAnimationFrame(cuadro);
  });
}

borrar?.addEventListener("click", async () => {
  if (ocupado) return;
  const confirmado = await confirmarBorradoChat();
  if (!confirmado) return;
  operar(async () => {
    await Promise.all([
      desintegrarConversacion(),
      pedir("/conversaciones/" + id, "DELETE"),
    ]);
    seleccionar(nuevoId(), chatVacio());
    toggleHistorial(false);
    await listarChats();
  });
});

raiz.addEventListener("enginex:navegado", () => {
  cochePagina = cocheDePagina(raiz.dataset);
  if (!chat.mensajes.length) {
    chat = chatVacio();
    mostrarChat();
  } else {
    actualizarCabecera();
  }
});

actualizarCabecera();
if (!abrirBtn) {
  iniciarConversaciones();
} else if (sessionStorage.getItem("enginex.chat.abierto") === "1") {
  abrirPanel();
}
}

inicializarAsistente();
