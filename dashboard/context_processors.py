from .forms import SubmissionCreateForm


def submit_form(request):
    if request.user.is_authenticated and request.user.is_student:
        return {"submit_form": SubmissionCreateForm(auto_id="submit_%s")}
    return {}
