# Vigilancia Inteligente de Intoxicación por Mercurio — Bolivia

**Versión 0.2.0 · Prototipo de vigilancia epidemiológica offline**

Aplicación local para registrar y versionar fichas epidemiológicas, revisar información sobre exposición a mercurio, explorar alertas y planificar visitas de brigadas. La distribución verificada opera sin acceso a Internet después de la instalación y mantiene los datos en el equipo que la ejecuta.

El prototipo está destinado a demostraciones con **datos sinteeticos**. La Guía Técnica N.º 537 del Ministerio de Salud y Deportes de Bolivia orienta el motor de reglas implementado. La equivalencia ítem por ítem con la ficha oficial, la certificación normativa, la eficacia diagnóstica y el uso asistencial quedan fuera de la verificación actual. [Reglas implementadas](config/normative_rules.json) · [Contrato de captura](docs/DATA_CONTRACT.md) · [Limitaciones](LIMITATIONS.md)

## Arquitectura y flujo de datos

```mermaid
flowchart LR
    A["Captura Streamlit"] --> C["Validación y guardado explícito"]
    B["Texto o WAV local / Vosk"] --> N["spaCy y revisión humana"]
    N --> A
    C --> D["SQLite / ficha versionada"]
    D --> E["Motor de reglas Guía 537"]
    D --> F["Instantánea prelaboratorio / M1 y M3A"]
    D --> G["Panel de laboratorio explícito / M3B"]
    D --> H["Demanda comunitaria / DBSCAN y OR-Tools"]
    D --> J["Exportación local CSV o JSON"]
```

| Componente | Implementación |
| --- | --- |
| Captura y persistencia | Streamlit recoge fechas, estados de observación, exposición, manifestaciones y resultados de laboratorio. SQLite conserva versiones e historial, separa campos privados y permite respaldo y restauración. |
| Texto y voz | spaCy y reglas locales generan propuestas para 34 campos autorizados. Vosk transcribe audio localmente. La persona usuaria confirma la transcripción, revisa las propuestas y guarda la ficha de forma explícita. |
| Motor normativo | Reglas determinísticas de clasificación y alertas basadas en criterios implementados de la Guía 537. La aplicación muestra los criterios y su trazabilidad. |
| M1 y SHAP | Cinco desenlaces experimentales de triaje prelaboratorio con LightGBM y umbrales congelados. SHAP presenta contribuciones en escala log-odds para cada modelo independiente. |
| M3A | Fenotipado con distancia de Gower y perfiles HDBSCAN congelados. En inferencia se asigna por medoides y cobertura suficiente. |
| M3B | Isolation Forest para revisión preanalítica. Solo se evalúa con un panel explícito y una medición elegible en la escala del modelo. |
| Territorio | DBSCAN agrupa puntos comunitarios. OR-Tools estima una asignación de visitas según capacidad y restricciones. Las distancias son geodésicas y se conserva la demanda sin asignar. |
| Exportación | CSV y JSON con lista positiva de campos, separación de datos privados, protección CSV contra fórmulas y supresión de conteos territoriales pequeños. |

La captura operativa verificada se realiza en Streamlit. La sincronización o importación desde KoboToolbox queda fuera del flujo implementado en esta versión. Los cinco modelos de M1 usan una instantánea prelaboratorio que excluye las mediciones de laboratorio, los identificadores privados, los desenlaces y las variables latentes. El panel de laboratorio tiene una selección y trazabilidad propias. [Arquitectura](docs/ARCHITECTURE.md) · [Contrato de datos](docs/DATA_CONTRACT.md) · [NLP y voz](docs/NLP_SPEC.md) · [Vigilancia territorial](docs/TERRITORIAL_SPEC.md) · [Backend científico](src/README.md) · [Ingeniería de características y diseño de modelos](docs/ingenieria_caracteristicas.md)

## Estructura del repositorio

```text
vigilancia-mercurio-bolivia-mvp/
├── app/              Interfaz, contrato de captura, SQLite, NLP/voz y territorio
├── config/           Esquemas, configuración de variables y reglas normativas
├── docs/             Arquitectura, contratos, pruebas y evidencia de despliegue
├── mercurio_mvp_v4/  Generador y referencias históricas de la cohorte sintética
├── models/           Artefactos congelados y manifiesto científico
├── reports/          Auditoría y resultados de la cohorte sintética
├── scripts/          Preflight, instalación, arranque y asistente PowerShell
├── src/              Backend congelado, transformación e inferencia
├── tests/            Pruebas unitarias, de integración y fixtures ficticios
└── .streamlit/       Configuración de loopback y telemetría desactivada
```

El paquete de distribución aporta las wheels, la cohorte sintética con claves y los recursos de voz inventariados. En una instalación, `data/local/vigilancia.db` es la base predeterminada creada por el instalador. Mantenga las bases, respaldos, audio, registros temporales y credenciales fuera de Git. [Instalación](INSTALL.md) · [Lista de exclusión](.gitignore)

## Requisitos y compatibilidad

| Entorno | Evidencia |
| --- | --- |
| Ubuntu 24.04 LTS x86_64, CPython 3.12.3, glibc 2.39 | Instalación limpia, arranque e inferencia en Ubuntu real con red externa deshabilitada. |
| Windows con PowerShell de 64 bits y Ubuntu 24.04 en WSL2 | Flujo del instalador probado en laboratorio con PowerShell y un puente hacia Ubuntu real. La edición versionada selecciona `System32\wsl.exe`. La prueba física integral en Windows queda pendiente de registro. |
| Debian 13 x86_64, CPython 3.12.14, glibc 2.41 | Entorno de referencia verificado para la distribución original. |

El correctivo admite CPython 3.12 desde 3.12.3, ABI `cp312`, glibc desde 2.39 y SQLite desde 3.37. Requiere `venv`, `ensurepip` y `libgomp.so.1`. En Ubuntu, los paquetes correspondientes son `python3.12-venv` y `libgomp1`. El procedimiento de preparación permite fijar glibc a la versión ya instalada. Las 84 wheels originales se reutilizan. El mayor requisito de glibc observado en sus binarios fue `GLIBC_2.28`. [Verificación y prerrequisitos en Ubuntu](docs/UBUNTU_24_04.md) · [Inventario de wheels](docs/WHEEL_AUDIT.tsv) · [Informe de la distribución original](docs/RELEASE_REPORT.md)

## Instalación rápida

Obtenga el TAR.GZ de v0.2.0 y el correctivo por el canal privado de distribución. El repositorio contiene el código y los instaladores, y el paquete contiene el inventario y los recursos verificados.

### Windows PowerShell y WSL2

Compruebe que su distribución aparece con versión 2. Desde la raíz del repositorio, ejecute en PowerShell de 64 bits:

```powershell
wsl.exe --list --verbose
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\descargar_prototipo.ps1 -Distribucion 'Ubuntu-24.04' -Conectado
```

Use el nombre de distribución que muestra WSL. El asistente da prioridad al TAR.GZ completo que ya esté en Descargas. Si dispone de las cuatro partes privadas de la modalidad conectada, el asistente las ensambla, verifica sus huellas y obtiene 83 wheels de PyPI durante la preparación inicial. Después instala desde archivos locales verificados. Si conserva las 31 partes de la distribución original y sus dos archivos de huellas, omita `-Conectado` para usar ese conjunto. [Guía de instalación Windows y WSL2](INSTALL.md)

### Ubuntu 24.04 y Linux x86_64

En una carpeta nueva, con el TAR.GZ original y el correctivo recibidos por el canal privado:

```bash
set -e
base=vigilancia-mercurio-bolivia-offline-0.2.0-linux-x86_64.tar.gz
correctivo="$PWD/compat-ubuntu-24.04.tar.gz"
printf '%s  %s\n' c00daa2f12d9ae62aefeba86a76d1350d9e4e937ce27e67c40033dac56f2fd56 "$base" | sha256sum -c -
printf '%s  %s\n' 510129f8e09ce7e09adff906ace4efd38f4b155047c89290aa0394f206d24b83 "$correctivo" | sha256sum -c -
tar -xzf "$base"
cd vigilancia-mercurio-bolivia-offline
sha256sum -c --strict --quiet SHA256SUMS
tar -xzf "$correctivo"
printf '%s  SHA256SUMS\n' f8b3272b804d148bf5905d03be0071d9d2d86c512156377cded6a37e3718f644 | sha256sum -c -
sha256sum -c --strict --quiet SHA256SUMS
python3.12 scripts/setup_offline.py
python3.12 scripts/start_offline.py --port 8501
```

Abra **http://127.0.0.1:8501**. Para un ensayo aislado, especifique la misma ruta de base ficticia en el instalador y el lanzador mediante `--database`. Ctrl+C detiene Streamlit. [Recorrido y respaldo](QUICKSTART.md) · [Verificación de la corrección](docs/UBUNTU_24_04.md)

## Calidad e integridad científica

- **182 pruebas aprobadas** en Ubuntu 24.04, sin fallos ni omisiones. La regresión usa los CSV históricos del repositorio para paridad, fixtures acústicos ficticios y el modelo Vosk inventariado. Con esos recursos y pytest en el entorno de desarrollo, ejecute `T05_REQUIRE_ASSETS=1 python -m pytest -q`. [Procedimiento de regresión y recursos](docs/DEPLOYMENT.md) · [Plan de pruebas](docs/TEST_PLAN.md)
- **31 verificaciones SHA-256 científicas aprobadas**. Cubren 12 fuentes, 3 archivos de configuración, 10 artefactos y 6 archivos de datos. El SHA-256 del manifiesto científico es `20a3bdbcb261ac1f024eaf635d77b8ed60d18fcd19f3a5261e7d913c8d0f209c`. El manifiesto de distribución se verifica por separado. El flujo de instalación solo carga modelos congelados. [Manifiesto científico](models/manifest.json) · [Evidencia del correctivo](docs/UBUNTU_24_04.md)
- Se comprobaron LightGBM, SHAP, HDBSCAN, spaCy, Vosk, OR-Tools y la salud HTTP de Streamlit. La aceptación física con desconexión y micrófono en destino permanece pendiente de verificación documentada. [Lista de liberación](docs/RELEASE_CHECKLIST.md)

## Autoría, licencia y contexto

El historial de Git registra a **Jhonny Vladimir Alvarez Poma** entre los autores del proyecto. El código representa un prototipo de demostración para vigilancia de exposición a mercurio en Bolivia con una cohorte sintética. [Historial de contribuciones](https://github.com/JVladimirAlvarez-source/vigilancia-mercurio-bolivia-mvp/graphs/contributors) · [Especificación del MVP](docs/MVP_SPEC.md)

Esta rama carece de un archivo de licencia global del proyecto. Las dependencias conservan sus licencias respectivas. El modelo Vosk español distribuido conserva su atribución y su licencia Apache 2.0. [Licencias y procedencia de la distribución](docs/RELEASE_REPORT.md)
