# Pruebas de caja negra con Selenium

Recorren el SGR en un navegador real, como lo haría un usuario, contra un servidor de pruebas
de Django con una base aislada (no toca los datos de desarrollo). Cada caso nace de un requisito
y declara su técnica de diseño en el nombre:

| Prefijo | Técnica |
| --- | --- |
| `pe` | Partición de equivalencia |
| `vl` | Análisis de valores límite |
| `td` | Tabla de decisión |
| `cu` | Caso de uso (recorrido completo) |

## Ejecutar

```bash
pip install -r requirements-dev.txt
python manage.py test e2e --pattern="e2e_*.py"
```

- Necesita Google Chrome instalado. Selenium descarga el driver solo.
- No corren con `python manage.py test`: el patrón `e2e_*.py` las deja fuera de la suite normal.
- Las capturas de cada caso quedan en `evidencias-pruebas/e2e/`. Si un caso falla, se guarda
  además una captura `.FALLO.png` con la pantalla en ese momento.

Variables opcionales: `E2E_HEADLESS=0` para ver el navegador, `E2E_BROWSER=firefox`,
`E2E_DRIVER` (ruta al driver), `E2E_BROWSER_ARGS` y `E2E_SCREENSHOTS`.

## Casos

| Clase | Caso | Requisito |
| --- | --- | --- |
| Acceso | `pe` credenciales válidas ingresan al inicio | RNF-004 |
| Acceso | `pe` credenciales inválidas muestran un error genérico | RNF-004, ACC-02 |
| Acceso | `pe` campos vacíos se informan por campo (navegador y servidor) | ACC-02 |
| Acceso | `vl` la cuenta se bloquea en el 5.º intento fallido | RNF-004 |
| Acceso | `cu` cerrar sesión y volver atrás no muestra la página protegida | ACC-03 (M-02) |
| Permisos | `td` menú y acceso directo según permisos | HU-26, ACC-01 |
| Permisos | `td` un usuario no ve ni abre registros de otra delegación | SEG-01, OWASP A01 |
| Mantenedores | `cu` crear una delegación desde el modal | CAT (CRUD) |
| Mantenedores | `pe` campos obligatorios vacíos no crean la delegación | CAT (validación) |
| Mantenedores | `vl` nombre de delegación admite hasta 50 caracteres | CAT (longitudes) |
| Mantenedores | `pe` RUT de funcionario válido e inválido | RC-11 |
| Mantenedores | `cu` exportar el listado de delegaciones a Excel | Exportación |
| Accesibilidad | `cu` foco de teclado visible en Exportar, paginación y Cancelar | UX-05, DEF-19 |
