from django.contrib.auth.decorators import login_not_required, login_required, permission_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpRequest, HttpResponse
from django.test import SimpleTestCase, override_settings
from django.urls import path
from django.views import View
from django.views.decorators.http import require_GET

from documents.checks import declares_access, models_define_str, views_declare_access


def bare(_request: HttpRequest) -> HttpResponse:
    return HttpResponse()


class Private(LoginRequiredMixin, View):
    pass


urlpatterns = [path("open/", bare), path("ok/", login_required(bare))]


class SystemChecks(SimpleTestCase):
    def test_project_passes_both_checks(self) -> None:
        assert models_define_str() == []
        assert views_declare_access() == []

    def test_access_declarations_survive_outer_decorators(self) -> None:
        assert not declares_access(bare)
        assert not declares_access(View.as_view())
        assert declares_access(require_GET(login_required(bare)))
        assert declares_access(permission_required("documents.view_document")(bare))

        def public(_request: HttpRequest) -> HttpResponse:
            return HttpResponse()

        # login_not_required stamps the function itself, so it gets its own view.
        assert declares_access(login_not_required(public))
        assert declares_access(Private.as_view())

    @override_settings(ROOT_URLCONF=__name__)
    def test_undeclared_view_is_reported(self) -> None:
        errors = views_declare_access()
        assert [error.id for error in errors] == ["documents.E002"]
        assert "'open/'" in errors[0].msg
