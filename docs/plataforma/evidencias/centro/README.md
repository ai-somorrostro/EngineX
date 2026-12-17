# Evidencias del centro

Todas las horas de los JSON están en UTC. Las capturas usan la hora del navegador de g6-gpu.

1. Abre ha-antes.json, ha-durante.json y ha-despues.json. Compara los nodos, el estado, los documentos y el resultado HTTP del CX-5. Se detuvo el servicio de Elasticsearch del nodo 2 con retorno automático. No se apagó la máquina.
2. En permisos.json se distinguen los privilegios consultados con _has_privileges de las búsquedas realmente rechazadas.
3. En scraping-antes.json y scraping-despues.json se guardan todos los ID y los campos técnicos de los modelos. El reinicio cambió el PID de Logstash de 71468 a 73280 el 17 de diciembre a las 11:42 UTC. La línea de control para activar la regla de formato se añadió más tarde.
4. En estado.json figuran marcas, muestras recientes de Metricbeat, reglas y sucesos del conector. Las capturas muestran la alerta, la ingesta, la operación y el chatbot. La captura del chatbot presenta métricas agregadas y omite el texto de las consultas.
5. En analizador-rotacion.json se recogen las respuestas de las pruebas de sinónimos y simulación de rollover. Los datos del índice activo no se alteraron.
