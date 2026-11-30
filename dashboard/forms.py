from uuid import uuid4

from django import forms
from django.utils.datastructures import MultiValueDict

from accounts.forms import BootstrapFormMixin

from .models import Comment, Post


class PostForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Post
        fields = ["title", "category", "location_tag", "body"]
        widgets = {"body": forms.Textarea(attrs={"rows": 4})}
        help_texts = {"location_tag": "Example: a café name, or USC Talamban."}

    def clean_title(self):
        title = self.cleaned_data["title"].strip()
        if len(title) < 5:
            raise forms.ValidationError("Title must be at least 5 characters long.")
        return title

    def clean_body(self):
        body = self.cleaned_data["body"].strip()
        if len(body) < 10:
            raise forms.ValidationError("Description must be at least 10 characters long.")
        return body


class SubmissionCreateForm(PostForm):
    submission_key = forms.UUIDField(initial=uuid4, widget=forms.HiddenInput)


class SubmissionDeleteForm(forms.Form):
    confirmation_error = "Confirm deletion before continuing."
    confirm = forms.ChoiceField(
        choices=[("true", "Yes, delete")],
        error_messages={"required": confirmation_error, "invalid_choice": confirmation_error},
    )

    def clean_confirm(self):
        if isinstance(self.data, MultiValueDict) and len(self.data.getlist(self.add_prefix("confirm"))) != 1:
            raise forms.ValidationError(self.confirmation_error)
        return self.cleaned_data["confirm"]


class VoteForm(forms.Form):
    value = forms.TypedChoiceField(choices=[("1", "Up"), ("-1", "Down")], coerce=int)


class CommentForm(forms.Form):
    max_body_length = Comment._meta.get_field("body").max_length
    body = forms.CharField(
        max_length=max_body_length,
        error_messages={
            "required": "Write something before posting a comment.",
            "max_length": f"Comments must be {max_body_length} characters or fewer.",
        },
    )
