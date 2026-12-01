# Compatibilidad de Vigilancia Mercurio Bolivia 0.2.0 con Ubuntu 24.04

La corrección reutiliza las 84 wheels de la distribución original. El paquete mínimo `compat-ubuntu-24.04.tar.gz` ocupa 22148 bytes y reemplaza cuatro archivos en una extracción nueva. Son el preflight de plataforma, la guía de instalación, el manifiesto de **distribución** y su inventario SHA-256. El manifiesto científico, los modelos, las seis matrices o tablas de datos auditadas, el backend congelado, la aplicación y el lock conservan sus bytes originales.

La plataforma de comprobación fue Ubuntu 24.04.5 LTS x86_64 con CPython 3.12.3 (`3.12.3-1ubuntu0.17`), glibc 2.39 (`2.39-0ubuntu8.9`) y `libgomp1` de Ubuntu. Se usó una imagen oficial de Ubuntu, con digest `sha256:562111b88caa79c71391c0c4d3c2114a7d5c35915c20561fd893cb1e07929e6b`. El preflight conserva CPython, ABI `cp312`, Linux x86_64 y SQLite 3.37 o posterior. Admite Python desde 3.12.3 dentro de la serie 3.12 y glibc desde 2.39. El manifiesto científico registra Python 3.12.14 como versión de origen, y la carga congelada valida el contrato, las huellas y los artefactos. El instalador original rechazó Ubuntu antes de importar las dependencias.

## Wheels

Se examinaron los requisitos de símbolos y enlaces dinámicos con `readelf -WVd`. Las 26 wheels nativas contienen 522 objetos ELF. El símbolo de glibc de versión más alta observado es `GLIBC_2.28` en PyArrow. El máximo de libstdc++ es `GLIBCXX_3.4.22`. Las otras 58 wheels carecen de objetos ELF. Cero wheels requieren glibc 2.41 y cero se sustituyeron o recompilaron. LightGBM requiere `libgomp.so.1` del sistema. [Auditoría por wheel](WHEEL_AUDIT.tsv)

## Resultados

| Comprobación | Estado | Evidencia |
| --- | --- | --- |
| Preflight 0.2.0 original en Ubuntu | FAIL reproducido | Rechazó CPython 3.12.3 y glibc 2.39 |
| Instalación limpia corregida y `pip check` | PASS | 195 entradas del inventario de distribución, 84 wheels originales. Contenedor con `--network none`, solo loopback |
| Regresión sin modificar la suite | PASS | 182 pasaron, 0 fallos, 0 omitidas, 51.34 s. 190 avisos de SHAP sobre el formato de salida |
| Integridad científica | PASS | 12 fuentes, 3 configuraciones, 10 artefactos y 6 archivos de datos. Manifiesto científico `20a3bdbcb261ac1f024eaf635d77b8ed60d18fcd19f3a5261e7d913c8d0f209c` |
| Componentes reales | PASS | Carga y predicción con los cinco modelos LightGBM M1, explicación SHAP, artefacto y extensión nativa de HDBSCAN, negación con spaCy, transcripción WAV con Vosk, resolución OR-Tools y salud HTTP de Streamlit en 127.0.0.1:8501 |
| Ruta inicial conectada | PASS | Se descargaron 83 wheels exactas desde `files.pythonhosted.org` y se reconstruyó el inventario. `srt==3.5.3` viaja como wheel original porque PyPI solo ofrece su distribución fuente |
| PowerShell | PASS en laboratorio | Probadas ambas rutas del instalador de distribución en PowerShell 7 sobre Linux, con el puente `wsl.exe` simulado hacia Ubuntu real. Se verificó en el script versionado el ensamblado y la reutilización con `-SoloPreparar` |
| Windows/WSL2 y navegador del equipo de destino | NOT_RUN | Pendientes la integración de WSL2, el reenvío a localhost y el dispositivo físico del usuario |

La primera ejecución de la suite obtuvo 181 PASS y 1 FAIL porque el TAR.GZ de producción excluye los tres CSV históricos que exige la prueba de paridad. Se incluyeron los CSV originales del mismo commit en el directorio de QA y se repitieron las 182 pruebas. No se cambió la suite ni se incorporaron esos CSV adicionales a la distribución. En la prueba de PyPI, el contenedor limpio necesitó la CA del proxy del laboratorio. Se mantuvieron la validación TLS y la verificación de cada tamaño y SHA-256.

Los comandos principales en Ubuntu fueron `sha256sum -c --strict --quiet SHA256SUMS`, `python3.12 scripts/setup_offline.py`, `python -m pip check`, `T05_REQUIRE_ASSETS=1 python -m pytest -q` y `python3.12 scripts/start_offline.py --port 8501`. El código base auditado es `7e0366e1e2c740f09cb7566198ec71c2f4b80ade`.

## Instalación en WSL2

En PowerShell, `wsl.exe --list --verbose` permite confirmar el nombre de la distribución y que aparece con versión 2. En Ubuntu, `uname -m`, `python3.12 --version` y `getconf GNU_LIBC_VERSION` muestran arquitectura, Python y glibc.

El script versionado requiere PowerShell de 64 bits y selecciona `System32\wsl.exe` dentro de la instalación de Windows. Si desea que el script abra la página de descarga, use `-PaginaDescarga` con la URL HTTPS que recibió por el canal privado.

Si el script indica que faltan `python3.12-venv` o `libgomp1`, instala estos prerrequisitos desde los repositorios de Ubuntu. Los dos paquetes de glibc se fijan explícitamente a sus versiones ya instaladas.

```bash
sudo apt-get update
sudo apt-get install --no-install-recommends python3.12-venv libgomp1 \
  "libc6=$(dpkg-query -W -f='${Version}' libc6)" \
  "libc-bin=$(dpkg-query -W -f='${Version}' libc-bin)"
```

Elige una de las rutas desde PowerShell.

- **TAR.GZ completo en Descargas**. Ejecuta `descargar_prototipo.ps1` sin `-Conectado`. El script reutiliza el TAR.GZ, verifica su SHA-256, extrae y verifica el inventario original, aplica el correctivo y verifica el inventario corregido antes de instalar.
- **Sin TAR.GZ completo**. Descarga las cuatro partes privadas `mercurio-noble-conectado-part-00.bin` a `mercurio-noble-conectado-part-03.bin`, de 41135242 bytes en total, y ejecuta el script con `-Conectado`. Las huellas de partes y del TAR.GZ están fijadas en el script. Ubuntu recupera el wheelhouse mediante HTTPS y luego la instalación usa exclusivamente las wheels locales verificadas. La aplicación abre en `http://localhost:8501` y opera con esos archivos locales.

El script usa una nueva ubicación dentro de Ubuntu, `~/.local/share/vigilancia-mercurio-bolivia/0.2.0-noble/`. Si hay fichas en otra instalación, quedan en su base previa. La guía de respaldo de la distribución permite migrarlas explícitamente.

## Aplicación manual de la corrección mínima

Con el TAR.GZ original y el correctivo verificados, ejecuta en un directorio nuevo de Ubuntu:

```bash
set -e
base=vigilancia-mercurio-bolivia-offline-0.2.0-linux-x86_64.tar.gz
correccion="$PWD/compat-ubuntu-24.04.tar.gz"
printf '%s  %s\n' c00daa2f12d9ae62aefeba86a76d1350d9e4e937ce27e67c40033dac56f2fd56 "$base" | sha256sum -c -
printf '%s  %s\n' 510129f8e09ce7e09adff906ace4efd38f4b155047c89290aa0394f206d24b83 "$correccion" | sha256sum -c -
tar -xzf "$base"
cd vigilancia-mercurio-bolivia-offline
sha256sum -c --strict --quiet SHA256SUMS
tar -xzf "$correccion"
printf '%s  SHA256SUMS\n' f8b3272b804d148bf5905d03be0071d9d2d86c512156377cded6a37e3718f644 | sha256sum -c -
sha256sum -c --strict --quiet SHA256SUMS
python3.12 scripts/setup_offline.py
python3.12 scripts/start_offline.py --port 8501
```
