from django.apps import AppConfig


class AccountsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.accounts'

    def ready(self):
        from django.contrib.auth.signals import user_logged_in
        user_logged_in.connect(record_generation, dispatch_uid="accounts.session_generation")


def record_generation(sender, request, user, **kwargs):
    if request is not None:
        request.session["portal_generation"] = user.session_generation
