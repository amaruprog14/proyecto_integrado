"""
Base de las pruebas de caja negra (end to end) con Selenium.

Las pruebas abren el SGR en un navegador real contra un servidor de pruebas de Django
(StaticLiveServerTestCase), con la misma base de pruebas aislada que usa la suite normal.
Solo usan lo que ve un usuario: URLs, etiquetas, botones y mensajes. No consultan el
código interno para decidir el resultado esperado; ese resultado sale del requisito.

Variables de entorno opcionales:
    E2E_BROWSER        chrome (por defecto) o firefox
    E2E_HEADLESS       1 (por defecto) para ejecutar sin ventana; 0 para ver el navegador
    E2E_DRIVER         ruta a chromedriver o geckodriver; si falta, Selenium Manager lo resuelve
    E2E_BROWSER_ARGS   argumentos extra para el navegador, separados por espacios
    E2E_SCREENSHOTS    carpeta de capturas (por defecto evidencias-pruebas/e2e)
"""
import os
import shlex
import shutil
import tempfile
from pathlib import Path

from django.conf import settings
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.core.cache import cache
from django.test import tag
from selenium import webdriver
from selenium.common.exceptions import NoSuchElementException, StaleElementReferenceException
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

WAIT_SECONDS = 10


def build_driver(download_dir):
    browser = os.getenv("E2E_BROWSER", "chrome").lower()
    headless = os.getenv("E2E_HEADLESS", "1") != "0"
    extra_args = shlex.split(os.getenv("E2E_BROWSER_ARGS", ""))
    driver_path = os.getenv("E2E_DRIVER")

    if browser == "firefox":
        options = webdriver.FirefoxOptions()
        if headless:
            options.add_argument("-headless")
        for arg in extra_args:
            options.add_argument(arg)
        options.set_preference("browser.download.folderList", 2)
        options.set_preference("browser.download.dir", str(download_dir))
        options.set_preference(
            "browser.helperApps.neverAsk.saveToDisk",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        service = webdriver.FirefoxService(executable_path=driver_path) if driver_path else None
        driver = webdriver.Firefox(options=options, service=service)
    else:
        options = webdriver.ChromeOptions()
        if headless:
            options.add_argument("--headless=new")
        for arg in ("--window-size=1366,900", "--no-sandbox", "--disable-dev-shm-usage", *extra_args):
            options.add_argument(arg)
        options.add_experimental_option("prefs", {
            "download.default_directory": str(download_dir),
            "download.prompt_for_download": False,
        })
        service = webdriver.ChromeService(executable_path=driver_path) if driver_path else None
        driver = webdriver.Chrome(options=options, service=service)
    driver.set_window_size(1366, 900)
    return driver


@tag("e2e")
class E2ETestCase(StaticLiveServerTestCase):
    """Un navegador por clase de prueba; las cookies se limpian antes de cada caso."""

    host = "127.0.0.1"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.download_dir = Path(tempfile.mkdtemp(prefix="sgr_e2e_descargas_"))
        cls.browser = build_driver(cls.download_dir)
        cls.screenshot_dir = Path(os.getenv("E2E_SCREENSHOTS", settings.BASE_DIR / "evidencias-pruebas" / "e2e"))
        cls.screenshot_dir.mkdir(parents=True, exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.quit()
        shutil.rmtree(cls.download_dir, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        cache.clear()
        self.browser.delete_all_cookies()

    def _callTestMethod(self, method):
        # Si el caso falla, deja una captura con el estado de la pantalla en ese momento.
        try:
            super()._callTestMethod(method)
        except Exception:
            self.screenshot(f"{self._testMethodName}.FALLO")
            raise

    # Navegación y espera -------------------------------------------------------------

    def open(self, path):
        self.browser.get(f"{self.live_server_url}{path}")

    def wait(self, seconds=WAIT_SECONDS):
        # La página puede recargarse mientras se lee: se reintenta en vez de fallar.
        return WebDriverWait(
            self.browser, seconds, ignored_exceptions=(NoSuchElementException, StaleElementReferenceException),
        )

    def wait_visible(self, by, value):
        return self.wait().until(EC.visibility_of_element_located((by, value)))

    def wait_clickable(self, by, value):
        return self.wait().until(EC.element_to_be_clickable((by, value)))

    def wait_for_path(self, path):
        self.wait().until(lambda d: d.current_url.split("?")[0] == f"{self.live_server_url}{path}")

    def wait_for_text(self, text):
        self.wait().until(lambda d: text in d.find_element(By.TAG_NAME, "body").text)

    def page_text(self):
        return self.browser.find_element(By.TAG_NAME, "body").text

    # Acciones de usuario ---------------------------------------------------------------

    def fill(self, element_id, value):
        field = self.wait_visible(By.ID, element_id)
        field.clear()
        field.send_keys(value)
        return field

    def login(self, username, password):
        self.open("/accounts/login/")
        self.fill("id_username", username)
        self.fill("id_password", password)
        form = self.browser.find_element(By.CSS_SELECTOR, "form.login-form")
        form.find_element(By.CSS_SELECTOR, "button[type=submit]").click()
        # Espera a que cargue la respuesta para no leer el formulario de la página anterior.
        self.wait().until(EC.staleness_of(form))

    def missing_required(self, form_selector):
        """Nombres de los campos que el navegador marca como obligatorios y vacíos."""
        return sorted(self.browser.execute_script(
            "return [...document.querySelector(arguments[0]).elements]"
            ".filter(e => e.validity && e.validity.valueMissing).map(e => e.name);",
            form_selector,
        ))

    def skip_browser_validation(self, form_selector):
        """Desactiva la validación HTML del formulario para comprobar la del servidor."""
        self.browser.execute_script(
            "const f = document.querySelector(arguments[0]); f.noValidate = true;"
            "[...f.elements].forEach(e => { e.removeAttribute('required'); e.removeAttribute('maxlength'); });",
            form_selector,
        )

    def open_create_modal(self, list_path):
        """Abre el listado y pulsa el botón de alta; devuelve el formulario del modal."""
        self.open(list_path)
        self.wait_clickable(By.CSS_SELECTOR, "a.maintainer-new-button").click()
        return self.wait_visible(By.CSS_SELECTOR, ".modal.show form")

    def submit_modal(self):
        self.browser.find_element(By.CSS_SELECTOR, ".modal.show form button[type=submit]").click()

    def wait_for_download(self, suffix, seconds=WAIT_SECONDS):
        def finished(_):
            files = [f for f in self.download_dir.iterdir() if f.suffix == suffix]
            return files[0] if files else False
        return self.wait(seconds).until(finished)

    def screenshot(self, name):
        """Guarda la evidencia del caso con el nombre del método de prueba."""
        path = self.screenshot_dir / f"{self.__class__.__name__}.{name}.png"
        self.browser.save_screenshot(str(path))
        return path
