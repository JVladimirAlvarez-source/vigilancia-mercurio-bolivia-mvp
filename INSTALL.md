# Instalación de la distribución offline

Plataforma de referencia probada: Debian 13 x86_64, glibc 2.41, CPython 3.12.14 con `venv` y `ensurepip`, y SQLite 3.37 o posterior. Use el mismo Python para instalar y lanzar. La prueba de referencia contó con 3 CPU visibles y aproximadamente 9,7 GiB de RAM. Son recursos observados, sin estimación de mínimo. El paquete requiere espacio para extraer el archivo y crear el entorno virtual. Windows nativo, macOS y ARM requieren una distribución propia y pruebas en destino.

Coloque el TAR.GZ y su archivo `.sha256` en el mismo directorio. Compruebe la huella publicada por el canal de entrega antes de ejecutar código. El checksum detecta alteraciones y no es una firma digital.

```bash
sha256sum -c vigilancia-mercurio-bolivia-offline-0.2.0-linux-x86_64.tar.gz.sha256
tar -xzf vigilancia-mercurio-bolivia-offline-0.2.0-linux-x86_64.tar.gz
cd vigilancia-mercurio-bolivia-offline
sha256sum -c SHA256SUMS
python3.12 scripts/setup_offline.py
python3.12 scripts/start_offline.py --port 8501
```

Abra **http://127.0.0.1:8501** en el mismo equipo. Ctrl+C cierra el servidor. El instalador usa exclusivamente las wheels verificadas, valida M1, NLP, Vosk y OR-Tools e inicializa `data/local/vigilancia.db`. `SHA256SUMS` contiene la huella del manifiesto. La huella externa del TAR.GZ cubre también la lista de checksums.

Un entorno existente se conserva. Si una instalación se interrumpe, use un destino nuevo como `--venv .venv-reintento` y pase ese mismo valor al lanzador. Si el puerto está ocupado elija otro puerto local, por ejemplo `--port 8502`. El lanzador acepta una ruta absoluta a su script desde otro directorio. La opción `--database` permite escoger otra base y debe coincidir cuando se instala y se lanza. Conserve las bases y sus respaldos al cambiar de paquete.

Para la aceptación física, desconecte Wi-Fi y Ethernet, mantenga loopback, verifique la ausencia de acceso externo y ejecute los comandos anteriores sobre una extracción nueva. Complete el recorrido de QUICKSTART, incluido micrófono, exportaciones, cierre, reinicio y recuperación. Revise las solicitudes de red del navegador y del servidor. Registre el equipo, versiones, fecha y resultado. [Pruebas y criterios](docs/TEST_PLAN.md)
