import re
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.shortcuts import redirect, render
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from django.utils.encoding import force_str
from django.utils.crypto import constant_time_compare
from django.utils.http import url_has_allowed_host_and_scheme, urlsafe_base64_decode
from django.views.decorators.debug import sensitive_post_parameters

from .backends import minutos_de_bloqueo
from .configuracion import leer_configuracion
from .correo import enviar_enlace_password
from .models import SolicitudRecuperacionCuenta
from .red import ip_cliente


User = get_user_model()

MAX_RECUPERACIONES_POR_HORA = 3


def _role_options():
    """
    Roles disponibles en el registro público. ADMIN nunca aparece; los roles con
    código solo aparecen si el código está configurado en .env.
    """
    return [
        (valor, etiqueta)
        for valor, etiqueta in User.Rol.choices
        if valor in ("PART", "PON") or settings.CODIGOS_REGISTRO.get(valor)
    ]


def _clean_username(base: str) -> str:
    base = (base or "").strip().lower()
    base = re.sub(r"[^a-z0-9._-]", "", base)
    return base[:150] if base else "usuario"


def _generate_unique_username(email: str) -> str:
    local = (email or "").split("@")[0]
    base = _clean_username(local)
    username = base
    i = 1
    while User.objects.filter(username__iexact=username).exists():
        i += 1
        suffix = str(i)
        username = base[: (150 - len(suffix))] + suffix
    return username


def _safe_redirect(url_name: str, fallback: str = "principal:dashboard"):
    try:
        reverse(url_name)
        return redirect(url_name)
    except NoReverseMatch:
        return redirect(fallback)


def _redirect_por_rol(user):
    rol = getattr(user, "rol", None)

    if rol == "ADMIN":
        return _safe_redirect("administrador:dashboard")
    if rol == "COOR":
        return _safe_redirect("coordinador:dashboard")
    if rol == "EVAL":
        return _safe_redirect("evaluador:dashboard")
    if rol == "PON":
        return _safe_redirect("ponente:dashboard")
    if rol == "PART":
        return _safe_redirect("participante:panel_participante")

    return redirect("principal:dashboard")


def _next_seguro(request) -> str:
    """Devuelve ?next= solo si apunta a este mismo sitio."""
    destino = request.POST.get("next") or request.GET.get("next") or ""
    es_local = url_has_allowed_host_and_scheme(
        destino, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    )
    return destino if es_local else ""


def _render_login(request, form_data=None):
    return render(request, "principal/login.html", {
        "form_data": form_data or {},
        "next": _next_seguro(request),
    })


def _render_registrar(request, form_data=None):
    return render(request, "principal/registrar.html", {
        "form_data": form_data or {},
        "role_options": _role_options(),
        "roles_con_codigo": list(settings.CODIGOS_REGISTRO),
    })


def _render_recuperar(request, form_data=None):
    return render(request, "principal/recuperar_cuenta.html", {
        "form_data": form_data or {},
    })


def dashboard(request):
    return render(request, "principal/index.html")


@sensitive_post_parameters("password")
def login_view(request):
    if request.method == "GET":
        return _render_login(request)

    username_or_email = (request.POST.get("username") or "").strip()
    password = request.POST.get("password") or ""

    form_data = {"username": username_or_email}

    if not username_or_email or not password:
        messages.error(request, "Ingresa tu usuario o correo y tu contraseña.")
        return _render_login(request, form_data)

    # El backend acepta usuario o correo, bloquea intentos repetidos y rechaza cuentas inactivas.
    user = authenticate(request, username=username_or_email, password=password)

    if user is None:
        if getattr(request, "login_bloqueado", False):
            messages.error(
                request,
                f"Demasiados intentos fallidos. Espera {minutos_de_bloqueo()} minutos e inténtalo de nuevo.",
            )
        else:
            # Mismo mensaje en todos los casos para no revelar qué cuentas existen.
            messages.error(request, "Credenciales incorrectas o cuenta inactiva. Verifica tus datos.")
        return _render_login(request, form_data)

    login(request, user)
    destino = _next_seguro(request)
    return redirect(destino) if destino else _redirect_por_rol(user)


@sensitive_post_parameters("password", "confirm_password", "admin_code")
def registrar_view(request):
    if request.method == "GET":
        return _render_registrar(request)

    nombres = (request.POST.get("nombres") or "").strip()
    apellido_paterno = (request.POST.get("apellido_paterno") or "").strip()
    apellido_materno = (request.POST.get("apellido_materno") or "").strip()
    email = (request.POST.get("email") or "").strip().lower()
    rol = (request.POST.get("rol") or "PART").strip().upper()
    admin_code = (request.POST.get("admin_code") or "").strip()
    password = request.POST.get("password") or ""
    confirm = request.POST.get("confirm_password") or ""

    form_data = {
        "nombres": nombres,
        "apellido_paterno": apellido_paterno,
        "apellido_materno": apellido_materno,
        "email": email,
        "rol": rol,
    }

    if not nombres or not apellido_paterno or not email or not password or not confirm or not rol:
        messages.error(request, "Completa todos los campos obligatorios.")
        return _render_registrar(request, form_data)

    try:
        validate_email(email)
    except ValidationError:
        messages.error(request, "Ingresa un correo electrónico válido.")
        return _render_registrar(request, form_data)

    if password != confirm:
        messages.error(request, "Las contraseñas no coinciden.")
        return _render_registrar(request, form_data)

    valid_roles = {value for value, _ in _role_options()}
    if rol not in valid_roles:
        messages.error(request, "Selecciona un rol válido.")
        return _render_registrar(request, form_data)

    codigo = settings.CODIGOS_REGISTRO.get(rol)
    if codigo and not constant_time_compare(admin_code, codigo):
        messages.error(request, "Código de autorización inválido.")
        return _render_registrar(request, form_data)

    try:
        validate_password(password, User(email=email, first_name=nombres, last_name=apellido_paterno))
    except ValidationError as exc:
        messages.error(request, "Contraseña no válida: " + " ".join(exc.messages))
        return _render_registrar(request, form_data)

    if User.objects.filter(email__iexact=email).exists():
        messages.error(request, "Ese correo ya está registrado. Intenta iniciar sesión.")
        return _render_registrar(request, form_data)

    username = _generate_unique_username(email)

    User.objects.create_user(
        username=username,
        email=email,
        password=password,
        nombres=nombres,
        apellido_paterno=apellido_paterno,
        apellido_materno=apellido_materno,
        rol=rol,
    )

    messages.success(request, "Usuario registrado correctamente. Ahora puedes iniciar sesión.")
    return redirect("principal:login")


def recuperar_cuenta_view(request):
    if request.method == "GET":
        return _render_recuperar(request)

    email = (request.POST.get("email") or "").strip().lower()
    form_data = {"email": email}

    if not leer_configuracion().correo_habilitado:
        # Se avisa a todos por igual; no revela si el correo está registrado.
        messages.error(request, "La recuperación por correo no está disponible. Contacta a soporte.")
        return _render_recuperar(request, form_data)

    if not email:
        messages.error(request, "Ingresa tu correo electrónico.")
        return _render_recuperar(request, form_data)

    ok_msg = "Si el correo está registrado, recibirás instrucciones para recuperar tu cuenta."

    user = User.objects.filter(email__iexact=email, is_active=True).first()
    if user is not None:
        ahora = timezone.now()
        recientes = SolicitudRecuperacionCuenta.objects.filter(
            usuario=user, creado_en__gte=ahora - timedelta(hours=1)
        ).count()
        if recientes < MAX_RECUPERACIONES_POR_HORA:
            SolicitudRecuperacionCuenta.objects.create(
                usuario=user,
                expira_en=ahora + timedelta(seconds=settings.PASSWORD_RESET_TIMEOUT),
                ip_origen=ip_cliente(request),
                user_agent=(request.META.get("HTTP_USER_AGENT") or "")[:255],
            )
            enviar_enlace_password(
                request, user,
                "Recupera tu cuenta",
                "Recibimos una solicitud para restablecer tu contraseña. Si no fuiste tú, "
                "ignora este correo. Para continuar, entra al siguiente enlace:",
            )

    # Misma respuesta exista o no la cuenta.
    messages.success(request, ok_msg)
    return _render_recuperar(request, form_data)


@login_required
def salir(request):
    # Solo por POST: con GET, cualquier página externa podría cerrar la sesión.
    if request.method != "POST":
        return _redirect_por_rol(request.user)
    logout(request)
    messages.success(request, "Sesión cerrada correctamente.")
    return redirect("principal:login")


@sensitive_post_parameters("new_password1", "new_password2")
def set_password(request, uidb64, token):
    try:
        uid = force_str(urlsafe_base64_decode(uidb64))
        user = User.objects.get(pk=uid)
    except Exception:
        user = None

    if user is None or not default_token_generator.check_token(user, token):
        messages.error(request, "El enlace es inválido o ya expiró.")
        return redirect("principal:login")

    if request.method == "POST":
        form = SetPasswordForm(user, request.POST)
        if form.is_valid():
            form.save()
            SolicitudRecuperacionCuenta.objects.filter(usuario=user, activo=True).update(
                activo=False, usado_en=timezone.now()
            )
            messages.success(request, "Contraseña establecida correctamente. Ya puedes iniciar sesión.")
            return redirect("principal:login")
    else:
        form = SetPasswordForm(user)

    return render(request, "principal/set_password.html", {"form": form})
