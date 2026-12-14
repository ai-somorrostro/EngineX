import {cocheDePagina} from "./vehiculo.js";

const porId = id => document.getElementById(id);
const video = porId("camara");
const canvas = porId("captura-canvas");
const audioEl = porId("respuesta-audio");
const estadoPill = porId("estado-pill");
const estadoTexto = porId("estado-texto");
const vehiculoPill = porId("vehiculo-pill");
const subtitulo = porId("subtitulo");
const textoUsuario = porId("texto-usuario");
const textoAsistente = porId("texto-asistente");
const fuentesLista = porId("fuentes-lista");
const btnGirar = porId("btn-girar");
const btnMicro = porId("btn-micro");
const microEtiqueta = porId("micro-etiqueta");
const btnEnviar = porId("btn-enviar");
const btnAudioManual = porId("btn-audio-manual");
const btnColgar = porId("btn-colgar");
const permisosCaja = porId("permisos");
const permisosMensaje = porId("permisos-mensaje");
const btnReintentar = porId("btn-reintentar");

let contextoCoche = cocheDePagina();

let stream = null;
let audioCtx = null;
let modoCamara = "environment";
let silenciado = false;
let procesando = false;
let reproduciendo = false;
let preguntaAnterior = "";
let urlAudioPendiente = "";

const PRE_ROLL_BLOQUES = 5;
const SILENCIO_FIN_MS = 1150;
const MAX_GRABACION_MS = 12000;
let bloquesPreRoll = [];
let bloquesActivos = [];
let framesVoz = 0;
let grabando = false;
let inicioGrabacionMs = 0;
let ultimoSonidoMs = 0;
let ruidoBase = 0.008;

function actualizarEstado(fase, texto) {
  estadoPill.dataset.fase = fase;
  estadoTexto.textContent = texto;
}

function actualizarVehiculo(coche) {
  if (!coche?.marca || !coche?.modelo) return;
  const etiqueta = [coche.marca, coche.modelo, coche.anio].filter(Boolean).join(" ").toUpperCase();
  vehiculoPill.textContent = etiqueta;
  vehiculoPill.hidden = false;
}

actualizarVehiculo(contextoCoche);

function actualizarEspejo() {
  video.classList.toggle("espejo", modoCamara === "user");
}

function arrayBufferABase64(buffer) {
  const bytes = new Uint8Array(buffer);
  let binario = "";
  const paso = 0x8000;
  for (let i = 0; i < bytes.length; i += paso) {
    binario += String.fromCharCode(...bytes.subarray(i, i + paso));
  }
  return btoa(binario);
}

function escribirAscii(view, offset, texto) {
  for (let i = 0; i < texto.length; i += 1) {
    view.setUint8(offset + i, texto.charCodeAt(i));
  }
}

function codificarWav16k(chunks, sampleRateOrigen) {
  const total = chunks.reduce((suma, bloque) => suma + bloque.length, 0);
  if (!total) return "";

  const unido = new Float32Array(total);
  let offset = 0;
  for (const bloque of chunks) {
    unido.set(bloque, offset);
    offset += bloque.length;
  }

  const objetivo = 16000;
  let muestras = unido;
  if (sampleRateOrigen !== objetivo) {
    const ratio = sampleRateOrigen / objetivo;
    const longitud = Math.max(1, Math.round(unido.length / ratio));
    muestras = new Float32Array(longitud);
    for (let i = 0; i < longitud; i += 1) {
      const pos = i * ratio;
      const idx = Math.floor(pos);
      const frac = pos - idx;
      const s0 = unido[idx] ?? 0;
      const s1 = unido[Math.min(idx + 1, unido.length - 1)] ?? s0;
      muestras[i] = s0 + (s1 - s0) * frac;
    }
  }

  const wav = new ArrayBuffer(44 + muestras.length * 2);
  const view = new DataView(wav);
  escribirAscii(view, 0, "RIFF");
  view.setUint32(4, 36 + muestras.length * 2, true);
  escribirAscii(view, 8, "WAVE");
  escribirAscii(view, 12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, objetivo, true);
  view.setUint32(28, objetivo * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  escribirAscii(view, 36, "data");
  view.setUint32(40, muestras.length * 2, true);

  let posByte = 44;
  for (let i = 0; i < muestras.length; i += 1) {
    const muestra = Math.max(-1, Math.min(1, muestras[i]));
    view.setInt16(posByte, muestra < 0 ? muestra * 0x8000 : muestra * 0x7fff, true);
    posByte += 2;
  }
  return arrayBufferABase64(wav);
}

function capturarFotograma() {
  if (!video.videoWidth || !video.videoHeight) return "";
  const maxLado = 768;
  const escala = Math.min(1, maxLado / Math.max(video.videoWidth, video.videoHeight));
  canvas.width = Math.max(1, Math.round(video.videoWidth * escala));
  canvas.height = Math.max(1, Math.round(video.videoHeight * escala));
  const ctx = canvas.getContext("2d");
  if (!ctx) return "";
  ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
  const dataUrl = canvas.toDataURL("image/jpeg", 0.82);
  return dataUrl.split(",")[1] || "";
}

function limpiarAudioRespuesta() {
  if (urlAudioPendiente) {
    URL.revokeObjectURL(urlAudioPendiente);
    urlAudioPendiente = "";
  }
  audioEl.removeAttribute("src");
  btnAudioManual.hidden = true;
}

function mostrarSubtitulo(pregunta, respuesta, fuentes) {
  textoUsuario.hidden = !pregunta;
  textoUsuario.textContent = pregunta ? `Tú: ${pregunta}` : "";
  textoAsistente.hidden = !respuesta;
  textoAsistente.textContent = respuesta ? `Antonio Lobato: ${respuesta}` : "";

  fuentesLista.replaceChildren();
  const enlaces = (fuentes || []).filter(fuente => typeof fuente.url === "string" && fuente.url.startsWith("/manuales/"));
  for (const fuente of enlaces.slice(0, 3)) {
    const enlace = document.createElement("a");
    enlace.href = fuente.url;
    enlace.target = "_blank";
    enlace.rel = "noopener";
    enlace.textContent = `${fuente.manual} · pág. ${fuente.pagina}`;
    fuentesLista.append(enlace);
  }
  fuentesLista.hidden = enlaces.length === 0;
  subtitulo.hidden = !pregunta && !respuesta;
}

async function reproducirRespuesta() {
  btnAudioManual.hidden = true;
  reproduciendo = true;
  actualizarEstado("hablando", "Antonio Lobato está hablando…");
  try {
    await audioEl.play();
  } catch {
    reproduciendo = false;
    btnAudioManual.hidden = false;
    actualizarEstado("listo", "Pulsa «Oír respuesta» para reproducir");
  }
}

function reproducirWavBase64(base64) {
  limpiarAudioRespuesta();
  const bytes = Uint8Array.from(atob(base64), caracter => caracter.charCodeAt(0));
  urlAudioPendiente = URL.createObjectURL(new Blob([bytes], {type: "audio/wav"}));
  audioEl.src = urlAudioPendiente;
  return reproducirRespuesta();
}

function mostrarEstadoMicro() {
  if (silenciado) actualizarEstado("silenciado", "Micrófono silenciado");
  else actualizarEstado("listo", "Conectado · Habla cuando quieras");
}

function terminarRespuesta() {
  reproduciendo = false;
  limpiarAudioRespuesta();
  mostrarEstadoMicro();
}

audioEl.addEventListener("ended", terminarRespuesta);
audioEl.addEventListener("error", terminarRespuesta);
btnAudioManual.addEventListener("click", reproducirRespuesta);

async function enviarConsulta() {
  if (!grabando || procesando || !audioCtx) return;
  const bloques = bloquesActivos;
  bloquesActivos = [];
  procesando = true;
  grabando = false;
  btnEnviar.hidden = true;
  actualizarEstado("procesando", "Transcribiendo y analizando cámara…");

  try {
    const resp = await fetch("/api/videollamada/consultar", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({
        audio_b64: codificarWav16k(bloques, audioCtx.sampleRate),
        imagen_b64: capturarFotograma(),
        marca: contextoCoche.marca,
        modelo: contextoCoche.modelo,
        anio: contextoCoche.anio,
        anterior: preguntaAnterior,
      }),
    });
    const datos = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(typeof datos.detail === "string" ? datos.detail : "Error al procesar la videollamada.");
    }

    if (datos.estado === "sin_audio") {
      actualizarEstado("listo", "No se detectó voz · Habla cuando quieras");
      return;
    }

    preguntaAnterior = datos.pregunta || preguntaAnterior;
    if (datos.coche) {
      contextoCoche = datos.coche;
      actualizarVehiculo(contextoCoche);
    }
    mostrarSubtitulo(datos.pregunta, datos.respuesta, datos.fuentes);

    if (datos.audio_b64) {
      await reproducirWavBase64(datos.audio_b64);
    } else {
      actualizarEstado("listo", "Respuesta mostrada (sin audio TTS)");
    }
  } catch (error) {
    actualizarEstado("listo", error.message || "Error de conexión · Inténtalo de nuevo");
  } finally {
    procesando = false;
  }
}

function procesarMicrofono(evento) {
  if (silenciado || procesando || reproduciendo) return;
  // El navegador reutiliza el buffer de entrada en la siguiente llamada.
  const bloque = new Float32Array(evento.inputBuffer.getChannelData(0));
  let suma = 0;
  for (const muestra of bloque) suma += muestra * muestra;
  const rms = Math.sqrt(suma / bloque.length);
  const ahora = performance.now();

  if (grabando) {
    bloquesActivos.push(bloque);
    const umbral = Math.min(0.045, Math.max(0.011, ruidoBase * 2.2));
    if (rms > umbral) ultimoSonidoMs = ahora;
    if (ahora - ultimoSonidoMs >= SILENCIO_FIN_MS || ahora - inicioGrabacionMs >= MAX_GRABACION_MS) {
      enviarConsulta();
    }
    return;
  }

  bloquesPreRoll.push(bloque);
  if (bloquesPreRoll.length > PRE_ROLL_BLOQUES) bloquesPreRoll.shift();
  ruidoBase = ruidoBase * 0.96 + Math.min(rms, 0.03) * 0.04;
  const umbral = Math.min(0.055, Math.max(0.014, ruidoBase * 2.8));
  framesVoz = rms > umbral ? framesVoz + 1 : 0;
  if (framesVoz < 2) return;

  grabando = true;
  framesVoz = 0;
  inicioGrabacionMs = ultimoSonidoMs = ahora;
  bloquesActivos = bloquesPreRoll;
  bloquesPreRoll = [];
  btnEnviar.hidden = false;
  actualizarEstado("grabando", "Escuchando tu pregunta…");
}

function configurarMicrofono(mediaStream) {
  const Contexto = window.AudioContext || window.webkitAudioContext;
  audioCtx = new Contexto();
  const fuente = audioCtx.createMediaStreamSource(mediaStream);
  const procesador = audioCtx.createScriptProcessor(4096, 1, 1);
  const silencio = audioCtx.createGain();
  silencio.gain.value = 0;
  procesador.onaudioprocess = procesarMicrofono;
  fuente.connect(procesador).connect(silencio).connect(audioCtx.destination);
}

const resolucion = {width: {ideal: 1280}, height: {ideal: 720}};

async function conectarMedios() {
  permisosCaja.close();
  actualizarEstado("listo", "Solicitando cámara y micrófono…");
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      video: {facingMode: {ideal: modoCamara}, ...resolucion},
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
    modoCamara = stream.getVideoTracks()[0]?.getSettings().facingMode || modoCamara;
    video.srcObject = stream;
    actualizarEspejo();
    configurarMicrofono(stream);
    if (audioCtx.state === "suspended") {
      await audioCtx.resume().catch(() => {});
    }
    actualizarEstado("listo", "Conectado · Habla cuando quieras");
  } catch (error) {
    liberarMedios();
    const denegado = error?.name === "NotAllowedError" || error?.name === "PermissionDeniedError";
    permisosMensaje.textContent = denegado
      ? "Has bloqueado cámara o micrófono. Habilita los permisos en el navegador y pulsa el botón para reintentar."
      : "No se encontró cámara o micrófono disponible en este dispositivo.";
    permisosCaja.showModal();
    actualizarEstado("silenciado", "Sin acceso a cámara o micrófono");
  }
}

async function instalarCamara(criterio, modo) {
  const captura = await navigator.mediaDevices.getUserMedia({video: {...resolucion, ...criterio}});
  const nueva = captura.getVideoTracks()[0];
  if (!stream) {
    nueva.stop();
    return;
  }
  for (const pista of stream.getVideoTracks()) stream.removeTrack(pista);
  stream.addTrack(nueva);
  video.srcObject = stream;
  modoCamara = nueva.getSettings().facingMode || modo;
  actualizarEspejo();
}

async function girarCamara() {
  if (!stream || btnGirar.disabled) return;
  btnGirar.disabled = true;
  const actual = stream.getVideoTracks()[0];
  const idActual = actual?.getSettings().deviceId;
  const modoAnterior = modoCamara;
  const siguienteModo = modoCamara === "user" ? "environment" : "user";
  try {
    const dispositivos = await navigator.mediaDevices.enumerateDevices().catch(() => []);
    const camaras = dispositivos.filter(dispositivo => dispositivo.kind === "videoinput");
    if (camaras.length === 1 && actual?.readyState === "live") {
      actualizarEstado("listo", "No hay otra cámara disponible en este dispositivo");
      return;
    }
    const indice = camaras.findIndex(camara => camara.deviceId === idActual);
    // Algunos móviles solo permiten abrir una cámara a la vez.
    actual?.stop();
    await instalarCamara({facingMode: {ideal: siguienteModo}}, siguienteModo);
    const nueva = stream?.getVideoTracks()[0];
    if (camaras.length > 1 && idActual && nueva?.getSettings().deviceId === idActual) {
      const otra = camaras[(indice + 1) % camaras.length];
      nueva.stop();
      await instalarCamara({deviceId: {exact: otra.deviceId}}, siguienteModo);
    }
  } catch {
    if (actual?.readyState === "ended" && stream) {
      const anterior = idActual ? {deviceId: {exact: idActual}} : {facingMode: {ideal: modoAnterior}};
      await instalarCamara(anterior, modoAnterior).catch(() => {});
    }
    actualizarEstado("listo", "No se pudo cambiar de cámara");
  } finally {
    btnGirar.disabled = false;
  }
}

btnGirar.addEventListener("click", girarCamara);

btnMicro.addEventListener("click", async () => {
  if (audioCtx?.state === "suspended") {
    await audioCtx.resume().catch(() => {});
  }
  silenciado = !silenciado;
  btnMicro.setAttribute("aria-pressed", silenciado ? "false" : "true");
  microEtiqueta.textContent = silenciado ? "Silenciado" : "Escuchando";
  btnMicro.setAttribute("aria-label", silenciado ? "Activar micrófono" : "Silenciar micrófono");
  for (const pista of stream?.getAudioTracks() || []) pista.enabled = !silenciado;
  if (silenciado) {
    grabando = false;
    framesVoz = 0;
    bloquesActivos = [];
    bloquesPreRoll = [];
    btnEnviar.hidden = true;
  }
  if (!procesando && !reproduciendo) mostrarEstadoMicro();
});

btnEnviar.addEventListener("click", enviarConsulta);

function liberarMedios() {
  for (const pista of stream?.getTracks() || []) pista.stop();
  stream = null;
  video.srcObject = null;
  audioCtx?.close().catch(() => {});
  audioCtx = null;
}

function colgar() {
  navigator.sendBeacon?.("/api/videollamada/descargar");
  liberarMedios();
  limpiarAudioRespuesta();
  window.close();
  if (!window.closed) location.assign("/");
}

btnColgar.addEventListener("click", colgar);
permisosCaja.addEventListener("cancel", colgar);
btnReintentar.addEventListener("click", conectarMedios);
window.addEventListener("pagehide", () => navigator.sendBeacon?.("/api/videollamada/descargar"));

if (!navigator.mediaDevices?.getUserMedia) {
  permisosMensaje.textContent = "Este navegador o URL no permite usar cámara y micrófono (usa localhost o HTTPS).";
  btnReintentar.hidden = true;
  permisosCaja.showModal();
} else {
  fetch("/api/videollamada/cargar", {method: "POST"}).catch(() => {});
  conectarMedios();
}
