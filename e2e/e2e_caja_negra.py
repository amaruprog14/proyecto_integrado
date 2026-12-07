"""
Pruebas de caja negra del SGR con Selenium (Proyecto 4, plan de pruebas).

Cada caso nace de un requisito y declara la técnica de diseño de caja negra que usa:
    PE  partición de equivalencia
    VL  análisis de valores límite
    TD  tabla de decisión
    CU  caso de uso (recorrido completo de un usuario)

No forman parte de `python manage.py test` porque el patrón de nombre (e2e_*.py) no
coincide con el de la suite normal (test*.py). Se ejecutan con:

    python manage.py test e2e --pattern="e2e_*.py"

Requieren `pip install -r requirements-dev.txt` y Google Chrome (o Firefox con E2E_BROWSER=firefox).
"""
from io import BytesIO

from django.contrib.auth.models import Permission, User
from django.test import override_settings
from django.urls import reverse
from openpyxl import load_workbook
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys

from accounts.models import Delegation, Official
from e2e.base import E2ETestCase

PASSWORD = "Clave-E2E-2026"
GENERIC_ERROR = "Usuario, correo o contraseña incorrectos."
LOCKED_ERROR = "Demasiados intentos fallidos"
FORBIDDEN_TITLE = "No tienes permiso para ver esta página"
NOT_FOUND_TITLE = "No encontramos lo que buscas"
REQUIRED_NAME_ERROR = "Ingresa el nombre de la delegación."
REQUIRED_ADDRESS_ERROR = "Ingresa la dirección."
INVALID_RUT_ERROR = "Ingresa un RUT o RUN chileno válido"


def official_user(username, delegation=None, permissions=()):
    """Cuenta de funcionario activa con los permisos indicados (app.codename)."""
    user = User.objects.create_user(username, f"{username}@example.test", PASSWORD)
    Official.objects.create(
        user=user, full_name=username.replace(".", " ").title(), national_id=f"RUT-{username.upper()}",
        email=f"{username}@example.test", delegation=delegation,
    )
    for dotted in permissions:
        app_label, codename = dotted.split(".")
        user.user_permissions.add(Permission.objects.get(content_type__app_label=app_label, codename=codename))
    return user


@override_settings(LOGIN_MAX_FAILED_ATTEMPTS=5, LOGIN_LOCKOUT_MINUTES=10)
class AccesoCajaNegraTests(E2ETestCase):
    """RNF-004 y ACC-01 a ACC-03: ingreso, errores, bloqueo y cierre de sesión."""

    def setUp(self):
        super().setUp()
        self.user = official_user("ana.e2e")

    def test_pe_credenciales_validas_ingresan_al_inicio(self):
        """PE · clase válida: usuario activo con su contraseña entra al inicio con su nombre visible."""
        self.login("ana.e2e", PASSWORD)

        self.wait_for_path(reverse("home"))
        self.assertIn("Ana E2E", self.page_text())
        self.screenshot("test_pe_credenciales_validas_ingresan_al_inicio")

    def test_pe_credenciales_invalidas_muestran_un_error_generico(self):
        """PE · clases inválidas: clave errónea y usuario inexistente dan el mismo mensaje y no entran."""
        for username, password in (("ana.e2e", "Incorrecta-1"), ("nadie.e2e", PASSWORD)):
            with self.subTest(usuario=username):
                self.login(username, password)

                alert = self.wait_visible(By.CSS_SELECTOR, ".alert-danger")
                self.assertIn(GENERIC_ERROR, alert.text)
                self.assertIn(reverse("login"), self.browser.current_url)
        self.screenshot("test_pe_credenciales_invalidas_muestran_un_error_generico")

    def test_pe_campos_vacios_se_informan_por_campo(self):
        """PE · clase inválida: con usuario y contraseña vacíos no se envía y cada campo queda marcado.

        Se verifican las dos capas: el navegador detiene el envío y, si esa validación se
        salta (formulario sin validación HTML), el servidor también rechaza cada campo.
        """
        self.open(reverse("login"))
        self.browser.find_element(By.CSS_SELECTOR, "form.login-form button[type=submit]").click()
        self.assertEqual(self.missing_required("form.login-form"), ["password", "username"])
        self.assertIn(reverse("login"), self.browser.current_url)
        self.screenshot("test_pe_campos_vacios_se_informan_por_campo.navegador")

        self.skip_browser_validation("form.login-form")
        self.browser.find_element(By.CSS_SELECTOR, "form.login-form button[type=submit]").click()
        self.wait().until(lambda d: len(d.find_elements(By.CSS_SELECTOR, ".auth-field-error")) >= 2)
        self.assertIn(reverse("login"), self.browser.current_url)
        self.screenshot("test_pe_campos_vacios_se_informan_por_campo.servidor")

    def test_vl_la_cuenta_se_bloquea_en_el_quinto_intento_fallido(self):
        """VL · límite de 5 intentos: el 4.º aún da el error normal, el 5.º bloquea incluso la clave correcta."""
        for _ in range(4):
            self.login("ana.e2e", "Incorrecta-1")
            self.wait_for_text(GENERIC_ERROR)
        self.assertNotIn(LOCKED_ERROR, self.page_text())

        self.login("ana.e2e", "Incorrecta-1")
        self.wait_for_text(LOCKED_ERROR)

        self.login("ana.e2e", PASSWORD)
        self.wait_for_text(LOCKED_ERROR)
        self.assertIn(reverse("login"), self.browser.current_url)
        self.screenshot("test_vl_la_cuenta_se_bloquea_en_el_quinto_intento_fallido")

    def test_cu_cerrar_sesion_y_volver_atras_no_muestra_la_pagina_protegida(self):
        """CU · ACC-03 (caso manual M-02): tras cerrar sesión, Atrás y recargar llevan al ingreso."""
        self.login("ana.e2e", PASSWORD)
        self.wait_for_path(reverse("home"))
        self.open(reverse("my_profile"))
        self.wait_for_text("Ana E2E")

        self.wait_clickable(By.CSS_SELECTOR, "form.nav-session-form button[type=submit]").click()
        self.wait().until(lambda d: reverse("my_profile") not in d.current_url)
        self.browser.back()
        self.browser.refresh()

        self.wait().until(lambda d: reverse("login") in d.current_url)
        self.assertNotIn("Cerrar sesión", self.page_text())
        self.screenshot("test_cu_cerrar_sesion_y_volver_atras_no_muestra_la_pagina_protegida")


class PermisosCajaNegraTests(E2ETestCase):
    """RNF-004, HU-26 y OWASP A01: el menú y el acceso dependen de los permisos y del ámbito."""

    def test_td_menu_y_acceso_directo_segun_permisos(self):
        """TD · reglas: permiso de Ítems × permiso de Delegaciones → enlaces visibles y acceso a la URL."""
        User.objects.create_superuser("admin.e2e", "admin.e2e@example.test", PASSWORD)
        official_user("solo.items.e2e", permissions=["configuration.view_item"])
        official_user("sin.permisos.e2e")
        items, delegations = reverse("item_maintainer"), reverse("delegation_list")
        # (usuario, ve Ítems, ve Delegaciones, puede abrir Delegaciones)
        table = (
            ("admin.e2e", True, True, True),
            ("solo.items.e2e", True, False, False),
            ("sin.permisos.e2e", False, False, False),
        )
        for username, sees_items, sees_delegations, opens_delegations in table:
            with self.subTest(usuario=username):
                self.browser.delete_all_cookies()
                self.login(username, PASSWORD)
                self.wait_for_path(reverse("home"))

                links = {a.get_attribute("pathname") for a in self.browser.find_elements(By.CSS_SELECTOR, "a.maintainer-sidebar-link")}
                self.assertEqual(items in links, sees_items)
                self.assertEqual(delegations in links, sees_delegations)

                self.open(delegations)
                if opens_delegations:
                    self.wait_visible(By.CSS_SELECTOR, "a.maintainer-new-button")
                else:
                    self.wait_for_text(FORBIDDEN_TITLE)
                self.screenshot(f"test_td_menu_y_acceso_directo_segun_permisos.{username}")

    def test_td_un_usuario_no_ve_ni_abre_registros_de_otra_delegacion(self):
        """TD · ámbito propio vs ajeno: la delegación ajena no aparece y su URL responde como inexistente."""
        own = Delegation.objects.create(delegation_name="Zona Propia E2E", address="Calle 1", commune="La Serena")
        foreign = Delegation.objects.create(delegation_name="Zona Ajena E2E", address="Calle 2", commune="La Serena")
        official_user("gestor.e2e", delegation=own, permissions=["accounts.view_delegation", "accounts.change_delegation"])

        self.login("gestor.e2e", PASSWORD)
        self.wait_for_path(reverse("home"))
        self.open(reverse("delegation_list"))
        self.wait_for_text("Zona Propia E2E")
        self.assertNotIn("Zona Ajena E2E", self.page_text())
        self.screenshot("test_td_un_usuario_no_ve_ni_abre_registros_de_otra_delegacion.listado")

        self.open(reverse("delegation_detail", args=[foreign.pk]))
        self.wait_for_text(NOT_FOUND_TITLE)
        self.assertNotIn("Zona Ajena E2E", self.page_text())
        self.screenshot("test_td_un_usuario_no_ve_ni_abre_registros_de_otra_delegacion.detalle")


class MantenedoresCajaNegraTests(E2ETestCase):
    """CRUD de Delegaciones y Funcionarios desde los modales, y exportación a Excel."""

    def setUp(self):
        super().setUp()
        User.objects.create_superuser("admin.e2e", "admin.e2e@example.test", PASSWORD)
        self.login("admin.e2e", PASSWORD)
        self.wait_for_path(reverse("home"))

    def test_cu_crear_una_delegacion_desde_el_modal(self):
        """CU · alta de delegación: el registro nuevo aparece en el listado con su código."""
        self.open_create_modal(reverse("delegation_list"))
        self.fill("id_delegation_name", "Delegación Selenium")
        self.fill("id_address", "Avenida de Prueba 123")
        self.submit_modal()

        self.wait().until(lambda d: not d.find_elements(By.CSS_SELECTOR, ".modal.show"))
        self.wait_for_text("Delegación Selenium")
        self.assertIn("DEL-", self.page_text())
        self.screenshot("test_cu_crear_una_delegacion_desde_el_modal")

    def test_pe_campos_obligatorios_vacios_no_crean_la_delegacion(self):
        """PE · clase inválida: sin nombre ni dirección no se guarda; lo impiden el navegador y el servidor."""
        self.open_create_modal(reverse("delegation_list"))
        self.submit_modal()
        self.assertEqual(self.missing_required(".modal.show form"), ["address", "delegation_name"])
        self.screenshot("test_pe_campos_obligatorios_vacios_no_crean_la_delegacion.navegador")

        self.skip_browser_validation(".modal.show form")
        self.submit_modal()
        self.wait().until(lambda d: REQUIRED_NAME_ERROR in d.find_element(By.CSS_SELECTOR, ".modal.show").text)
        self.assertIn(REQUIRED_ADDRESS_ERROR, self.browser.find_element(By.CSS_SELECTOR, ".modal.show").text)
        self.screenshot("test_pe_campos_obligatorios_vacios_no_crean_la_delegacion.servidor")
        self.browser.find_element(By.CSS_SELECTOR, ".modal.show .btn-close, .modal.show [data-bs-dismiss=modal]").click()
        self.open(reverse("delegation_list"))
        self.assertNotIn("DEL-", self.page_text())

    def test_vl_nombre_de_delegacion_admite_hasta_50_caracteres(self):
        """VL · largo máximo 50: el campo corta en 50, ese nombre se guarda y el servidor rechaza 51."""
        name_50 = "Delegación límite " + "x" * 32
        self.assertEqual(len(name_50), 50)

        self.open_create_modal(reverse("delegation_list"))
        field = self.fill("id_delegation_name", name_50 + "Z")
        self.assertEqual(len(field.get_attribute("value")), 50)
        self.fill("id_address", "Calle Límite 50")
        self.submit_modal()
        self.wait().until(lambda d: not d.find_elements(By.CSS_SELECTOR, ".modal.show"))
        self.open(reverse("delegation_list"))
        self.wait_for_text(name_50)
        self.screenshot("test_vl_nombre_de_delegacion_admite_hasta_50_caracteres.50")

        # Máximo + 1 sin el límite del navegador: la validación del servidor debe rechazarlo.
        self.open_create_modal(reverse("delegation_list"))
        self.browser.execute_script("document.getElementById('id_delegation_name').removeAttribute('maxlength')")
        self.fill("id_delegation_name", "Otra delegación " + "y" * 35)
        self.fill("id_address", "Calle Límite 51")
        self.submit_modal()
        self.wait().until(lambda d: d.find_elements(By.CSS_SELECTOR, ".modal.show .invalid-feedback, .modal.show .is-invalid"))
        self.assertTrue(self.browser.find_elements(By.CSS_SELECTOR, ".modal.show"))
        self.screenshot("test_vl_nombre_de_delegacion_admite_hasta_50_caracteres.51")

    def test_pe_rut_de_funcionario_valido_e_invalido(self):
        """PE · RUT con dígito verificador erróneo (inválido) y correcto (válido) al crear un funcionario."""
        self.open_create_modal(reverse("official_maintainer"))
        self.fill("id_full_name", "Funcionaria Selenium")
        self.fill("id_email", "funcionaria.selenium@example.test")
        self.fill("id_national_id", "12.345.678-9")
        self.submit_modal()
        self.wait().until(lambda d: INVALID_RUT_ERROR in d.find_element(By.CSS_SELECTOR, ".modal.show").text)
        self.screenshot("test_pe_rut_de_funcionario_valido_e_invalido.invalido")

        self.fill("id_national_id", "12.345.678-5")
        self.submit_modal()
        self.wait().until(lambda d: not d.find_elements(By.CSS_SELECTOR, ".modal.show"))
        self.wait_for_text("Funcionaria Selenium")
        self.screenshot("test_pe_rut_de_funcionario_valido_e_invalido.valido")

    def test_cu_exportar_el_listado_de_delegaciones_a_excel(self):
        """CU · exportación: el botón descarga un .xlsx con los registros del listado."""
        for name in ("Delegación Norte E2E", "Delegación Sur E2E"):
            Delegation.objects.create(delegation_name=name, address="Calle 1", commune="La Serena")
        self.open(reverse("delegation_list"))
        self.wait_for_text("Delegación Norte E2E")
        self.screenshot("test_cu_exportar_el_listado_de_delegaciones_a_excel")

        self.wait_clickable(By.CSS_SELECTOR, "a.maintainer-export-button").click()

        workbook = load_workbook(BytesIO(self.wait_for_download(".xlsx").read_bytes()), read_only=True)
        values = {cell for row in workbook.active.values for cell in row}
        self.assertIn("Delegación Norte E2E", values)
        self.assertIn("Delegación Sur E2E", values)


class AccesibilidadCajaNegraTests(E2ETestCase):
    """UX-05 (RNF-012) y DEF-19: el foco de teclado debe verse en cada control."""

    def tab_until(self, selector, max_tabs=120):
        self.browser.execute_script("document.activeElement && document.activeElement.blur(); window.scrollTo(0, 0);")
        for _ in range(max_tabs):
            ActionChains(self.browser).send_keys(Keys.TAB).perform()
            if self.browser.execute_script("return document.activeElement.matches(arguments[0])", selector):
                return self.browser.switch_to.active_element
        self.fail(f"Con {max_tabs} pulsaciones de Tab no se llegó a {selector}")

    def outline(self, element):
        return self.browser.execute_script(
            "const s = getComputedStyle(arguments[0]); return [s.outlineStyle, parseFloat(s.outlineWidth) || 0];", element,
        )

    def test_cu_foco_de_teclado_visible_en_exportar_y_paginacion(self):
        """CU · recorrido con Tab: Exportar a Excel, los números de página y Cancelar muestran un contorno con foco."""
        User.objects.create_superuser("admin.e2e", "admin.e2e@example.test", PASSWORD)
        for number in range(20):
            Delegation.objects.create(delegation_name=f"Delegación teclado {number:02d}", address="Calle 1", commune="La Serena")
        self.login("admin.e2e", PASSWORD)
        self.wait_for_path(reverse("home"))
        self.open(reverse("delegation_list"))
        self.wait_for_text("Delegación teclado")

        for selector, name in (("a.maintainer-export-button", "exportar"), (".maintainer-pagination a.page-link", "paginacion")):
            with self.subTest(control=name):
                element = self.tab_until(selector)
                style, width = self.outline(element)
                self.assertNotEqual(style, "none")
                self.assertGreaterEqual(width, 2)
                self.browser.execute_script("arguments[0].scrollIntoView({block: 'center'})", element)
                self.screenshot(f"test_cu_foco_de_teclado_visible_en_exportar_y_paginacion.{name}")

        with self.subTest(control="cancelar del modal"):
            self.open_create_modal(reverse("delegation_list"))
            cancel = None
            for _ in range(15):
                ActionChains(self.browser).send_keys(Keys.TAB).perform()
                if self.browser.execute_script("return document.activeElement.matches('.modal.show .attention-entry-cancel')"):
                    cancel = self.browser.switch_to.active_element
                    break
            self.assertIsNotNone(cancel, "Con Tab no se llegó al botón Cancelar del modal")
            style, width = self.outline(cancel)
            self.assertNotEqual(style, "none")
            self.assertGreaterEqual(width, 2)
            self.screenshot("test_cu_foco_de_teclado_visible_en_exportar_y_paginacion.cancelar")
