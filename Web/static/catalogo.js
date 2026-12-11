function activarFiltros(formulario) {
  const lista = document.querySelector("#coches");
  const mas = document.querySelector("#mas-resultados");
  const cantidad = document.querySelector("#total-coches");
  const estado = document.querySelector("#estado-catalogo");
  const aviso = estado.querySelector("p");
  const sinResultados = aviso.textContent;
  let peticion;
  let esperaBusqueda;

  const observador = "IntersectionObserver" in window
    ? new IntersectionObserver(([entrada]) => {
        if (entrada.isIntersecting) cargarMas();
      }, {rootMargin: "320px 0px"})
    : null;

  function cargarMas() {
    const enlace = mas.querySelector("a");
    if (!peticion && enlace) cargar(new URLSearchParams(enlace.search), true);
  }

  async function cargar(parametros, acumular = false) {
    peticion?.abort();
    const actual = new AbortController();
    peticion = actual;
    observador?.unobserve(mas);
    lista.setAttribute("aria-busy", "true");
    try {
      const respuesta = await fetch(`/catalogo/resultados?${parametros}`, {signal: actual.signal});
      if (!respuesta.ok) throw new Error("Error al consultar el catálogo");
      const html = await respuesta.text();
      if (actual.signal.aborted) return;
      const plantilla = document.createElement("template");
      plantilla.innerHTML = html;
      const coches = plantilla.content.querySelector("#coches");
      const paginaSiguiente = plantilla.content.querySelector("#mas-resultados");
      if (acumular) {
        lista.append(...coches.children);
      } else {
        lista.replaceChildren(...coches.children);
        const url = new URL(location.href);
        url.search = parametros;
        history.replaceState(null, "", url);
      }
      Object.assign(lista.dataset, coches.dataset);
      const total = Number(coches.dataset.total);
      cantidad.textContent = `${total} ${total === 1 ? "modelo" : "modelos"}`;
      aviso.textContent = sinResultados;
      estado.hidden = total > 0;
      mas.replaceChildren(...paginaSiguiente.children);
      mas.hidden = paginaSiguiente.hidden;
      if (!mas.hidden) observador?.observe(mas);
    } catch {
      if (actual.signal.aborted) return;
      aviso.textContent = "No se pudo cargar el catálogo. Vuelve a intentarlo.";
      estado.hidden = false;
    } finally {
      if (peticion === actual) {
        peticion = null;
        lista.removeAttribute("aria-busy");
      }
    }
  }

  function buscar() {
    clearTimeout(esperaBusqueda);
    const parametros = new URLSearchParams();
    for (const [campo, valor] of new FormData(formulario)) {
      if (valor.trim()) parametros.set(campo, valor.trim());
    }
    cargar(parametros);
  }

  formulario.addEventListener("submit", evento => {
    evento.preventDefault();
    buscar();
  });
  formulario.addEventListener("change", evento => {
    if (evento.target.matches("select")) buscar();
  });
  formulario.elements.q.addEventListener("input", () => {
    clearTimeout(esperaBusqueda);
    esperaBusqueda = setTimeout(buscar, 180);
  });
  mas.addEventListener("click", evento => {
    if (!evento.target.closest("a") || evento.ctrlKey || evento.metaKey || evento.shiftKey || evento.altKey) return;
    evento.preventDefault();
    cargarMas();
  });
  if (!mas.hidden) observador?.observe(mas);
}

function activarVisor(visor) {
  const fotogramas = JSON.parse(document.querySelector("#fotogramas").textContent);
  const foto = document.querySelector("#foto-coche");
  let posicion = 0;
  let indiceVisible = 0;
  let cargando = false;
  let arrastre;

  function envolver(indice) {
    return (indice % fotogramas.length + fotogramas.length) % fotogramas.length;
  }

  async function mostrar(indice) {
    posicion = envolver(indice);
    if (cargando || posicion === indiceVisible) return;

    cargando = true;
    const destino = posicion;
    const nueva = new Image();
    nueva.src = fotogramas[destino];

    try {
      await nueva.decode();
      if (posicion !== indiceVisible) {
        foto.src = nueva.src;
        indiceVisible = destino;
      }
    } catch {
      // Conserva el fotograma visible si falla la carga del PNG.
    } finally {
      cargando = false;
    }

    if (posicion !== destino) mostrar(posicion);
  }

  visor.addEventListener("pointerdown", (evento) => {
    if (!evento.isPrimary || evento.button !== 0) return;
    arrastre = { inicio: evento.clientX, posicion, id: evento.pointerId };
    visor.setPointerCapture(evento.pointerId);
    visor.classList.add("arrastrando");
  });
  visor.addEventListener("pointermove", (evento) => {
    if (evento.pointerId !== arrastre?.id) return;
    const salto = Math.trunc((arrastre.inicio - evento.clientX) / 9);
    mostrar(arrastre.posicion + salto);
  });
  visor.addEventListener("lostpointercapture", () => {
    arrastre = null;
    visor.classList.remove("arrastrando");
  });

  visor.addEventListener("keydown", (evento) => {
    if (evento.key !== "ArrowLeft" && evento.key !== "ArrowRight") return;
    evento.preventDefault();
    mostrar(posicion + (evento.key === "ArrowLeft" ? -1 : 1));
  });
  document.querySelector("#foto-anterior").addEventListener("click", () => mostrar(posicion - 1));
  document.querySelector("#foto-siguiente").addEventListener("click", () => mostrar(posicion + 1));
}

export function inicializarCatalogo() {
  const filtros = document.querySelector("#filtros");
  if (filtros && !filtros.dataset.iniciado) {
    filtros.dataset.iniciado = "1";
    activarFiltros(filtros);
  }

  const visor = document.querySelector(".visor.giratorio");
  if (visor && !visor.dataset.iniciado) {
    visor.dataset.iniciado = "1";
    activarVisor(visor);
  }

  const edicion = document.querySelector("#edicion");
  if (edicion && !edicion.dataset.iniciado) {
    edicion.dataset.iniciado = "1";
    edicion.addEventListener("change", () => edicion.form.requestSubmit());
  }
}

inicializarCatalogo();
