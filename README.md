# Personal Finance

Aplicacion local para importar recibos de nomina en PDF y consultar
percepciones, deducciones y neto recibido.

## Requisitos

- Python 3.11 o posterior
- Dependencias de `requirements.txt`

## Ejecucion

```powershell
python -m pip install -r requirements.txt
python app.py
```

Abre `http://127.0.0.1:5000`. El resumen revisa automáticamente los PDF de
`C:\Users\aleja\OneDrive\Recibos de nomina` y agrega los recibos que aún no
estén registrados. Al actualizar la página o volver al resumen, incorpora
los archivos nuevos; un mismo PDF no se suma dos veces.

El presupuesto mensual usa el ingreso neto de las nóminas pagadas en el mes.
Puedes distribuirlo en sobres por categoría, agregar categorías propias y
registrar gastos manualmente para descontarlos del sobre. No permite asignar
más dinero del ingreso neto mensual disponible. La lectura automática de
tickets todavía no está incluida.

Para usar otra carpeta, configura la variable `PAYROLL_FOLDER` antes de iniciar
la aplicación:

```powershell
$env:PAYROLL_FOLDER = "C:\ruta\a\mis\recibos"
python app.py
```

La opción **Importar recibo** también permite agregar un PDF individual.

Los PDF, copias locales y la base SQLite se almacenan dentro de `instance/`.