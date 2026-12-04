import {contestar, nuevoId, pedir} from "./conversacion.js";
import {cocheDePagina, modeloSinMarca} from "./vehiculo.js";

const porId = id => document.getElementById(id);
const raiz = porId("asistente-raiz");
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
const controles = [porId("asistente-enviar"), nuevo, borrar, historialBtn];

const cochePagina = cocheDePagina(raiz.dataset);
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
  const imagenes = elemento("div", "", "asistente-imagenes");
  const lista = elemento("ul", "", "asistente-fuentes");
  lista.setAttribute("aria-label", "Fuentes consultadas");
  const vistas = new Set();
  for (const fuente of fuentes) {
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
  if (imagenes.childElementCount) tarjeta.append(imagenes);
  tarjeta.append(lista);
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

  if (mensaje.manual_url) {
    const link = enlace(mensaje.manual_url, "Abrir el manual completo", "/manuales/");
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

function actualizarCabecera() {
  borrar.hidden = !chat.revision;
  const vehiculo = [chat.coche.marca, chat.coche.modelo, chat.coche.anio].filter(Boolean).join(" · ");
  const etiquetaVehiculo = porId("asistente-vehiculo");
  etiquetaVehiculo.textContent = vehiculo;
  etiquetaVehiculo.hidden = !vehiculo;
  const coche = chat.coche.marca && chat.coche.modelo ? chat.coche : cochePagina;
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
  const abierto = forzar ?? historialBtn.getAttribute("aria-expanded") !== "true";
  if (abrirBtn) historialNav.hidden = !abierto;
  historialBtn.setAttribute("aria-expanded", String(abierto));
}

async function listarChats(resultados) {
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

function enviar(texto) {
  texto = texto.trim();
  if (!texto) return;
  return operar(async () => {
    if (chat.mensajes.length > 298) throw new Error("Este chat alcanzó su límite. Abre uno nuevo para seguir.");
    const siguiente = structuredClone(chat);
    siguiente.titulo ||= texto.slice(0, 80);
    const pregunta = {rol: "usuario", texto};
    siguiente.mensajes.push(pregunta);
    if (!chat.mensajes.length) mensajesPanel.replaceChildren();
    mensajesPanel.append(mostrarMensaje(pregunta, false));
    mensajesPanel.scrollTop = mensajesPanel.scrollHeight;
    try {
      siguiente.mensajes.push({rol: "asistente", ...await contestar(siguiente, texto)});
      seleccionar(id, await pedir("/conversaciones/" + id, "PUT", siguiente));
      await listarChats();
      if (!panel.hidden) campo.focus({preventScroll: true});
    } catch (error) {
      mostrarChat();
      throw error;
    }
  }, "Preparando respuesta…");
}

function iniciarConversaciones() {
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
  panel.addEventListener("keydown", evento => {
    if (evento.key === "Escape") cerrarPanel();
  });
}
historialBtn.addEventListener("click", () => toggleHistorial());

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
borrar.addEventListener("click", () => {
  if (ocupado || !confirm("¿Borrar esta conversación y sus mensajes?")) return;
  operar(async () => {
    await pedir("/conversaciones/" + id, "DELETE");
    seleccionar(nuevoId(), chatVacio());
    toggleHistorial(false);
    await listarChats();
  });
});

actualizarCabecera();
if (!abrirBtn) {
  iniciarConversaciones();
} else if (sessionStorage.getItem("enginex.chat.abierto") === "1") {
  abrirPanel();
}
