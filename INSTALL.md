# Instalación de la distribución offline

La corrección de compatibilidad se verificó en Ubuntu 24.04 x86_64 con CPython 3.12.3 y glibc 2.39. La distribución original se verificó en Debian 13 x86_64 con CPython 3.12.14 y glibc 2.41. El instalador corregido admite CPython desde 3.12.3 dentro de la serie 3.12, glibc desde 2.39 y SQLite desde 3.37. Requiere `venv`, `ensurepip` y `libgomp.so.1`. Use el mismo Python para instalar y lanzar. El paquete requiere espacio para extraer el archivo y crear el entorno virtual. En Windows, use Ubuntu 24.04 en WSL2 y compruebe el arranque en el equipo de destino.

En Windows, compruebe que su distribución figure con versión **2** en `wsl.exe --list --verbose`. Abra PowerShell de 64 bits. Guarde el paquete original en Descargas o reciba las cuatro partes de la modalidad conectada por el canal privado de distribución. Desde la raíz del repositorio:

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\descargar_prototipo.ps1 -Distribucion 'Ubuntu-24.04' -Conectado
```

Use el nombre exacto mostrado por WSL. Si el TAR.GZ original está entero en Descargas, el script lo reutiliza, aplica el correctivo en una extracción nueva e instala desde sus wheels locales. Si solo dispone de las cuatro partes, `-Conectado` recupera las wheels oficiales de PyPI durante la preparación inicial y las verifica. El script recoge las descargas del navegador conforme llegan. Use `-CarpetaDescargas` si el navegador guarda en otra carpeta. El parámetro opcional `-PaginaDescarga` acepta la URL HTTPS privada entregada al usuario. El archivo original y las instalaciones previas se conservan.

Para una instalación nativa en Ubuntu, aplique el correctivo sobre una extracción nueva del TAR.GZ original. El procedimiento completo verifica el paquete base, el correctivo y el inventario corregido antes de ejecutar `scripts/setup_offline.py`. La misma guía documenta la instalación de `python3.12-venv` y `libgomp1` con la glibc del sistema fijada a su versión instalada. [Procedimiento y evidencia de Ubuntu](docs/UBUNTU_24_04.md)

Abra **http://127.0.0.1:8501** en el mismo equipo. Ctrl+C cierra el servidor. El instalador usa exclusivamente las wheels verificadas, valida M1, NLP, Vosk y OR-Tools e inicializa `data/local/vigilancia.db`. `SHA256SUMS` contiene la huella del manifiesto. La huella externa del TAR.GZ cubre también la lista de checksums.

Un entorno existente se conserva. Si una instalación se interrumpe, use un destino nuevo como `--venv .venv-reintento` y pase ese mismo valor al lanzador. Si el puerto está ocupado elija otro puerto local, por ejemplo `--port 8502`. El lanzador acepta una ruta absoluta a su script desde otro directorio. La opción `--database` permite escoger otra base y debe coincidir cuando se instala y se lanza. Conserve las bases y sus respaldos al cambiar de paquete.

Para la aceptación física, desconecte Wi-Fi y Ethernet, mantenga loopback, verifique la ausencia de acceso externo y ejecute los comandos anteriores sobre una extracción nueva. Complete el recorrido de QUICKSTART, incluido micrófono, exportaciones, cierre, reinicio y recuperación. Revise las solicitudes de red del navegador y del servidor. Registre el equipo, versiones, fecha y resultado. [Pruebas y criterios](docs/TEST_PLAN.md)
