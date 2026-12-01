# Inicio rápido

Siga [INSTALL.md](INSTALL.md) para comprobar integridad, instalar sin red y abrir `http://127.0.0.1:8501`. Use exclusivamente fichas y audios ficticios.

1. En **Captura y registros**, complete una ficha e indique la fecha de notificación para finalizar. **Guardar borrador** crea una versión. Abra la ficha desde **Registros e historial** para recuperar sus valores y consultar versiones.
2. En **Asistente de texto**, escriba «Niega tos.» y pulse **Extraer propuestas**. Revise cada evidencia, acepte o rechace y pulse **Aplicar revisión al formulario**. Guarde explícitamente la ficha después de revisar.
3. En **Voz**, cargue un WAV de `data/demo/audio/` o grabe una frase ficticia. Pulse **Transcribir audio**. Corrija negaciones, cantidades y términos. Pulse **Confirmar transcripción**, extraiga propuestas y revise cada una. Un cambio de texto o audio exige volver a confirmar. Si falla voz, use **Texto** o la captura manual.
4. En **Evaluación de la ficha guardada y exportación**, seleccione la versión que quiere evaluar. Consulte el motor normativo, las cinco salidas experimentales de M1, la explicación SHAP del modelo independiente y M3A. Seleccione CSV o JSON para descargar localmente.
5. En **Muestras**, registre fecha y matriz. En **Resultados**, registre la medición ficticia y la unidad. En **Panel de resultados**, seleccione explícitamente los resultados de la versión y guarde el panel. Seleccione ese panel al evaluar para consultar M3B si es elegible.
6. En **Geografía de la versión**, guarde un punto comunitario ficticio con fuente. Para cambiarlo, cree una nueva versión y registre su geografía. En **Territorio y brigadas**, elija fichas persistidas o el escenario ficticio independiente, calcule agrupaciones y lance la optimización. Revise los insumos y descargue el agregado. Los grupos pequeños se suprimen.
7. Cierre con Ctrl+C. Vuelva a lanzar el mismo paquete con la misma base y recupere la ficha. El historial permite verificar que se conservaron las versiones anteriores.

## Respaldo y restauración

Desde la raíz del paquete, con la aplicación cerrada, ejecute los comandos siguientes sobre la base ficticia predeterminada. El destino del respaldo debe ser nuevo. La restauración se hace en otra base y conserva el original.

```bash
mkdir -p -m 700 data/local/backups
.venv/bin/python -c 'from app.storage import Storage; print(Storage("data/local/vigilancia.db").backup_database("data/local/backups/ejemplo.db"))'
.venv/bin/python -c 'from app.storage import Storage; s=Storage("data/local/recuperada.db"); print(s.restore_database("data/local/backups/ejemplo.db")); print(s.check_integrity())'
python3.12 scripts/start_offline.py --port 8501 --database data/local/recuperada.db
```

Si falla una huella, verifique una copia confiable del paquete. Si falta modelo, micrófono o solver, use los módulos disponibles. Si SQLite falla o hay conflicto de versión, compruebe el mensaje de guardado y conserve el borrador abierto mientras revisa la causa. SQLite y los respaldos carecen de cifrado. [Limitaciones](LIMITATIONS.md)
