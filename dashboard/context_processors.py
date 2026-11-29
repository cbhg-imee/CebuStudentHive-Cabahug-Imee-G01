from .forms import SubmissionCreateForm


def submit_form(request):
    if request.user.is_authenticated:
        return {"submit_form": SubmissionCreateForm(auto_id="submit_%s")}
    return {}
