import {inicializarCatalogo} from "./catalogo.js";
import {inicializarAsistente} from "./chat.js";

const PREFIJOS_EXCLUIDOS = ["/manuales/", "/imagenes/", "/fotos/", "/videollamada", "/api/", "/static/"];
let controladorActual = null;
let barraProgreso = null;

function obtenerBarra() {
  if (!barraProgreso) {
    barraProgreso = document.createElement("div");
    barraProgreso.className = "spa-progreso";
    barraProgreso.setAttribute("aria-hidden", "true");
    document.body.append(barraProgreso);
  }
  return barraProgreso;
}

function esEnlaceSpa(enlace) {
  if (!enlace || enlace.target === "_blank" || enlace.hasAttribute("download")) return false;
  let destino;
  try {
    destino = new URL(enlace.href, location.href);
  } catch {
    return false;
  }
  if (destino.origin !== location.origin) return false;
  if (PREFIJOS_EXCLUIDOS.some(prefijo => destino.pathname.startsWith(prefijo))) return false;
  if (destino.pathname === location.pathname && destino.search === location.search && destino.hash) return false;
  return true;
}

function actualizarNavegacion(url) {
  const ruta = url.pathname;
  const hash = url.hash;
  for (const enlace of document.querySelectorAll(".cabecera nav a")) {
    const destino = new URL(enlace.href, location.origin);
    let activo = false;
    if (destino.pathname === "/" && destino.hash === "#catalogo") {
      activo = (ruta === "/" && hash === "#catalogo") || ruta.startsWith("/coches/");
    } else if (destino.pathname === "/") {
      activo = ruta === "/" && hash !== "#catalogo";
    } else {
      activo = destino.pathname === ruta;
    }
    if (activo) enlace.setAttribute("aria-current", "page");
    else enlace.removeAttribute("aria-current");
  }
}

function aplicarDocumento(doc, url, opciones = {}) {
  const pieActual = document.querySelector("body > footer.pie");
  const asistenteFlotanteActual = document.querySelector("body > #asistente-raiz");

  document.title = doc.title;
  document.body.className = doc.body.className;

  const nuevoContenido = doc.querySelector("#contenido");
  const contenidoActual = document.querySelector("#contenido");
  if (nuevoContenido && contenidoActual) {
    contenidoActual.replaceChildren(...nuevoContenido.children);
    if (!opciones.conViewTransition) {
      contenidoActual.classList.remove("spa-entrando");
      void contenidoActual.offsetWidth;
      contenidoActual.classList.add("spa-entrando");
    }
  }

  const nuevoPie = doc.querySelector("body > footer.pie");
  const nuevoAsistenteFlotante = doc.querySelector("body > #asistente-raiz");

  if (doc.body.classList.contains("pagina-chat")) {
    pieActual?.remove();
    asistenteFlotanteActual?.remove();
    inicializarAsistente();
  } else {
    if (!pieActual && nuevoPie) {
      document.body.append(document.importNode(nuevoPie, true));
    }
    if (!asistenteFlotanteActual && nuevoAsistenteFlotante) {
      document.body.append(document.importNode(nuevoAsistenteFlotante, true));
      inicializarAsistente();
    } else if (asistenteFlotanteActual && nuevoAsistenteFlotante) {
      for (const attr of ["marca", "modelo", "anio", "foto"]) {
        if (nuevoAsistenteFlotante.dataset[attr]) asistenteFlotanteActual.dataset[attr] = nuevoAsistenteFlotante.dataset[attr];
        else delete asistenteFlotanteActual.dataset[attr];
      }
      asistenteFlotanteActual.dispatchEvent(new CustomEvent("enginex:navegado"));
    }
  }

  actualizarNavegacion(url);
  inicializarCatalogo();
  enviarPing();

  if (!opciones.desdePopstate) {
    const ancla = url.hash ? document.querySelector(url.hash) : null;
    if (ancla) ancla.scrollIntoView({behavior: "smooth"});
    else window.scrollTo({top: 0, behavior: "instant"});
  }
}

export async function navegar(destino, opciones = {}) {
  const url = new URL(destino, location.href);
  controladorActual?.abort();
  const controlador = new AbortController();
  controladorActual = controlador;

  const barra = obtenerBarra();
  barra.classList.remove("fin");
  barra.classList.add("activa");

  try {
    const respuesta = await fetch(url.href, {
      headers: {"X-Enginex-SPA": "1"},
      signal: controlador.signal,
    });
    if (!respuesta.ok) {
      location.href = url.href;
      return;
    }
    const html = await respuesta.text();
    if (controlador.signal.aborted) return;

    const finalUrl = new URL(respuesta.url || url.href, location.origin);
    const doc = new DOMParser().parseFromString(html, "text/html");

    if (!opciones.desdePopstate && finalUrl.href !== location.href) {
      history.pushState({scrollY: window.scrollY}, "", finalUrl.href);
    }

    const reducirMovimiento = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const panelFlotante = opciones.desdeAsistente ? document.querySelector(".asistente-flotante .asistente-panel") : null;
    if (panelFlotante) panelFlotante.style.viewTransitionName = "asistente-panel";

    if (document.startViewTransition && !reducirMovimiento) {
      const transicion = document.startViewTransition(() => {
        aplicarDocumento(doc, finalUrl, {...opciones, conViewTransition: true});
      });
      await transicion.finished.catch(() => {});
    } else {
      aplicarDocumento(doc, finalUrl, opciones);
    }
  } catch (error) {
    if (error.name !== "AbortError") location.href = url.href;
  } finally {
    if (controladorActual === controlador) {
      controladorActual = null;
      barra.classList.remove("activa");
      barra.classList.add("fin");
    }
  }
}

window.enginexNavegar = navegar;

document.addEventListener("click", evento => {
  if (evento.defaultPrevented || evento.button !== 0) return;
  if (evento.metaKey || evento.ctrlKey || evento.shiftKey || evento.altKey) return;
  const enlace = evento.target.closest("a");
  if (!esEnlaceSpa(enlace)) return;
  evento.preventDefault();
  navegar(enlace.href);
});

document.addEventListener("submit", evento => {
  if (evento.defaultPrevented) return;
  const formulario = evento.target;
  if (formulario.method.toLowerCase() !== "get" || formulario.id === "filtros") return;
  const accion = new URL(formulario.getAttribute("action") || location.href, location.href);
  if (accion.origin !== location.origin) return;
  evento.preventDefault();
  const params = new URLSearchParams(new FormData(formulario));
  accion.search = params.toString();
  navegar(accion.href);
});

window.addEventListener("popstate", () => {
  navegar(location.href, {desdePopstate: true});
});

window.addEventListener("hashchange", () => {
  actualizarNavegacion(new URL(location.href));
});

const esRutaConModelo = () => (
  location.pathname === "/"
  || location.pathname === "/asistente"
  || Boolean(document.querySelector(".asistente-flotante .asistente-panel:not([hidden])"))
);
let temporizadorPing = null;

function programarPing(esperaMs) {
  clearTimeout(temporizadorPing);
  temporizadorPing = setTimeout(enviarPing, esperaMs);
}

async function enviarPing() {
  if (document.hidden || !esRutaConModelo()) {
    programarPing(20000);
    return;
  }
  let siguienteMs = 20000;
  try {
    const respuesta = await fetch("/api/chat/ping", {method: "POST", keepalive: true});
    if (respuesta.ok) {
      const datos = await respuesta.json();
      window.__enginexModeloEstado = datos;
      window.dispatchEvent(new CustomEvent("enginex:modelo-estado", {detail: datos}));
      if (!datos.cargado) siguienteMs = 2500;
    }
  } catch {
    // Reintento normal en el siguiente ciclo.
  }
  programarPing(siguienteMs);
}

document.addEventListener("visibilitychange", () => {
  if (!document.hidden && esRutaConModelo()) enviarPing();
});

enviarPing();
