"""
Los permisos por rol empiezan a aplicarse de verdad. Hasta ahora la matriz no tenía
efecto y estaba vacía, así que cada rol recibe todo lo de su módulo: nadie pierde acceso
y el administrador retira lo que no quiera permitir.
"""
from django.db import migrations

INICIALES = {
    "COOR": [
        "coord_events_view", "coord_events_manage", "coord_schedule_manage", "coord_registrations_manage",
        "coord_evaluators_manage", "coord_rubrics_manage", "coord_spaces_manage",
        "coord_reports_view", "coord_reports_manage",
    ],
    "EVAL": ["eval_projects_view", "eval_projects_score", "eval_reports_view"],
    "PON": [
        "pon_events_view", "pon_submissions_create", "pon_submissions_update",
        "pon_submissions_delete", "pon_materials_upload", "pon_constancias_view",
    ],
    "PART": [
        "part_events_view", "part_registrations_create", "part_registrations_update",
        "part_registrations_delete", "part_constancias_view",
    ],
}


def asignar(apps, schema_editor):
    ContentType = apps.get_model("contenttypes", "ContentType")
    Permission = apps.get_model("auth", "Permission")
    Group = apps.get_model("auth", "Group")
    tipo, _ = ContentType.objects.get_or_create(app_label="principal", model="usuario")
    for rol, codigos in INICIALES.items():
        grupo, _ = Group.objects.get_or_create(name=f"SIGEP_ROLE_{rol}")
        grupo.permissions.set([
            Permission.objects.get_or_create(content_type=tipo, codename=codigo, defaults={"name": codigo})[0]
            for codigo in codigos
        ])


class Migration(migrations.Migration):
    dependencies = [
        ("principal", "0008_usuario_apellido_materno_usuario_apellido_paterno_and_more"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]
    operations = [migrations.RunPython(asignar, migrations.RunPython.noop)]
