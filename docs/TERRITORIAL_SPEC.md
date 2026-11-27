# M2_TERRITORIO

RF07 y RF08 · T07 con datos ficticios. La ficha, las predicciones y el manifiesto conservan sus contratos. Las agrupaciones describen proximidad de puntos, las rutas aproximan desplazamientos y las estimaciones de insumos son demostrativas.

## Geografía y corte

Desde una ficha guardada, **Geografía de la versión** usa `Storage.get_territorial_data(case_id, version)` y `Storage.save_territorial_data(case_id, case_version, *, community_id, scope, source, latitude, longitude, accuracy_m)`. SQLite aporta la fecha UTC. La ficha se identifica por caso y versión. Se acepta un registro por alcance `community` o `facility`, con fuente y clave explícitas. Latitud y longitud WGS84 deben presentarse juntas o quedar ambas ausentes. La precisión en metros es opcional. La acción explícita **Crear nueva versión para corregir geografía** conserva valores, estado y procedencia de la ficha y exige registrar la geografía de nuevo. Las evaluaciones de la versión anterior tampoco se trasladan. Una lectura que detecta cambios de puntero durante la consulta pide recalcular.

El identificador representa una ubicación ficticia definida por quien registra. Los homónimos con identificadores distintos se conservan separados. Un identificador compartido por lugares conocidos diferentes, o con coordenadas contradictorias, queda sin georreferenciar junto con toda su demanda. Una coordenada inválida, fuente ausente, identificador ausente o registro fuera del alcance se informa. Los duplicados idénticos de geografía se desduplican. Los contradictorios quedan excluidos del cálculo espacial. Si una notificación del grupo carece de un punto, no se le asigna otro por inferencia y el grupo se conserva fuera del cálculo. La precisión desconocida se cuenta por separado y permite un punto válido.

## Interfaces y agregación

| Interfaz | Contrato operativo |
|---|---|
| `read_current_records(storage)` | Lee versiones vigentes validadas con `Storage`. Descarta datos privados salvo la clave interna usada para deduplicar pacientes, que no sale en resultados. |
| `aggregate_demand(cases, predictions, geo, *, scope="community", cutoff=None, manifest_sha256=None)` | Una notificación por ficha vigente validada, incluso sin predicción o ubicación. Una consulta por notificación es el supuesto de demanda. Distingue pacientes distintos conocidos dentro de cada grupo, notificaciones sin ID, disponibilidad de evaluación, alerta y ubicación. |
| `cluster_communities(communities, eps_km=10.0, min_samples=2)` | Scikit-learn DBSCAN sobre coordenadas en radianes. Radio terrestre de 6371,0088 km y épsilon angular igual a épsilon en km dividido por ese radio. Orden estable de claves, sin ponderar por demanda. Etiqueta `-1` para aislados y nulo para demanda sin punto. |
| `prioritize(communities, policy="vulnerabilidad")` | Orden descriptivo configurable. Vulnerabilidad, alertas experimentales y demanda descendentes con clave de desempate, o demanda descendente. El orden no controla el solver. |
| `optimize_routes(communities, depot, fleet, distance_matrix, service_config)` | Plan por brigada, estado bruto del solver, demanda asignada, no asignada y excluida, costo y duración supuesta. |
| `estimate_supplies(served_patients, units_per_visit, buffer_fraction)` | Cada coeficiente lleva unidad y procedencia. Se calcula `ceil(asignadas × coeficiente × (1 + reserva))` con aritmética decimal. |
| `export_territorial(report, *, format)` | CSV o JSON con una sola fila por alcance y corte UTC de día, según lista positiva t07-v1. |

Las vulnerabilidades reutilizan `assess_vulnerability()` con edad canónica cuando está disponible. Las banderas se consolidan por persona dentro del grupo y el OR conserva desconocidos. Un paciente contado en varios grupos no se puede sumar como único regional. Las alertas usan la evaluación prelaboratorial más reciente de la misma versión hasta el corte, sin panel, con huella de instantánea comprobada y huella declarada del manifiesto esperado. Un empate con señales o instantáneas distintas se deja sin evaluación para el agregado. Se cuenta como máximo una alerta por notificación. La fecha de corte fija lo leído en la sesión. La API de Storage no reconstruye un padrón histórico para una fecha arbitraria.

## Modelo logístico y comprobación

Se implementa OR-Tools CP-SAT para poder comprobar el objetivo lexicográfico de manera explícita. Por vehículo y arco se usa una decisión binaria. Un circuito enlaza cada nodo servido con el depósito y el retorno. Los arcos hacia sí mismo marcan un nodo omitido. Cada comunidad es indivisible y puede ser visitada por una sola brigada. Cada circuito respeta su capacidad, distancia máxima opcional y jornada opcional. Las jornadas requieren una velocidad supuesta positiva. Se suman los minutos de cada arco y del servicio de cada comunidad, redondeados hacia arriba por separado.

La función maximiza `W × consultas asignadas − metros recorridos`, donde `W = (nodos + brigadas) × máximo costo de un arco + 1`. La suma de recorridos de todas las brigadas tiene a lo sumo `nodos + brigadas` arcos. Por tanto, asignar una consulta más siempre domina cualquier ahorro de distancia, y, a igual cobertura, se prefiere el menor recorrido. Una solución factible puede ser subóptima al agotarse el tiempo. La opción **Exigir cobertura completa** vuelve obligatorias todas las visitas georreferenciadas y permite demostrar inviabilidad. El plan predeterminado admite cobertura parcial y expone los nodos que superan toda capacidad individual.

Sin matriz suministrada, se usan metros enteros redondeados por arco Haversine, incluidos regreso y salida. Una matriz suministrada debe ser cuadrada, no negativa, con diagonal cero y fuente explícita, en el orden depósito y luego nodos georreferenciados con demanda positiva en el orden de entrada. La interfaz usa solo Haversine. Los resultados son aproximaciones geodésicas, sin información sobre caminos, transitabilidad o tiempos de viaje reales.

`OPTIMAL` acredita el óptimo del modelo configurado. `FEASIBLE` solo acredita factibilidad. `INFEASIBLE` prueba inviabilidad del modelo configurado. `UNKNOWN` devuelve `no_solution_found`, sin rutas. Se reportan separadamente entrada o solución inválidas, falta de dependencia y ausencia de demanda. La verificación independiente reconstruye el circuito, verifica unicidad, capacidad, distancia y jornada y comprueba que asignadas más no asignadas equivalen a la demanda georreferenciada. La demanda sin coordenadas se mantiene aparte.

## Interfaz, exportación y evidencia

**Territorio y brigadas** mantiene separadas las fuentes Fichas persistidas y Escenario ficticio. El escenario de prueba contiene geografía comunitaria. Al cambiar fuente, alcance, datos o parámetros espaciales se invalidan los resultados pertinentes. DBSCAN y el solver se lanzan mediante botones separados. El gráfico Plotly usa un plano WGS84 y no necesita teselas. Las tres pestañas clínicas siguen en Análisis clínico.

La exportación t07-v1 acepta un mínimo de cinco notificaciones. Si una categoría de un par tiene de una a cuatro consultas, se suprimen ambos conteos y, si procede, el kilometraje. La lista positiva conserva totales autorizados, rango de números de versión sin asociación individual, día de corte UTC, parámetros de análisis, procedencia clasificada y capacidad agregada. Excluye claves de comunidad, caso y paciente, coordenadas, resultados individuales y texto libre. El cruce de exportaciones puede revelar información residual. Los archivos del MVP son para uso ficticio local.

Con `tests/fixtures/territorial/demo.json` se observaron 20 notificaciones, 11 evaluaciones simuladas y 6 alertas simuladas. Con 10 km y dos comunidades mínimas, DBSCAN devolvió dos grupos y un aislado. De 18 consultas con ubicación se asignaron 9 y quedaron 9 sin asignar, incluidas 6 de un nodo sobredimensionado. Otras 2 quedaron fuera por falta de punto. El plan de dos brigadas con capacidades 5 y 4 obtuvo `OPTIMAL`, 138,975 km y, con 10 % de reserva, 10 fichas impresas y 5 sobres. Se verificó por AppTest y Chrome la ficha ficticia versionada, la planificación y la descarga CSV. JSON se verificó en pruebas.
