// En la ficha el modelo puede incluir la marca. La API los recibe por separado.
export function modeloSinMarca(marca, modelo) {
  const prefijo = marca.toLowerCase() + " ";
  return modelo.toLowerCase().startsWith(prefijo) ? modelo.slice(prefijo.length).trimStart() : modelo;
}

export function cocheDePagina(datos = {}) {
  const consulta = new URLSearchParams(location.search);
  const marca = datos.marca || consulta.get("marca") || "";
  const modelo = datos.modelo || consulta.get("modelo") || "";
  const anio = datos.anio || consulta.get("anio");
  return {marca, modelo: modeloSinMarca(marca, modelo), anio: anio ? Number(anio) : null};
}
