from collections import Counter
from uuid import uuid4

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, OuterRef, Q, Subquery, Sum
from django.db.models.functions import Coalesce
from django.http import Http404, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import ListView, TemplateView, UpdateView, DeleteView

from accounts.models import User
from accounts.views import role_home

from .forms import CommentForm, PostForm, SubmissionCreateForm, SubmissionDeleteForm, VoteForm
from .models import Comment, Post, Vote


def lock_actor(request, role):
    # Acquire the user lock before any post lock on mutation paths.
    actor = User.objects.select_for_update().filter(pk=request.user.pk, is_active=True).first()
    if actor is None or actor.role != role:
        raise PermissionDenied
    return actor


class RoleRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Anonymous -> login page. Wrong role -> 403.html."""
    required_role = None

    def test_func(self):
        return self.request.user.role == self.required_role


class StudentRequiredMixin(RoleRequiredMixin):
    required_role = User.Role.STUDENT


class AdminRequiredMixin(RoleRequiredMixin):
    required_role = User.Role.ADMIN


class StudentDashboardView(StudentRequiredMixin, ListView):
    template_name = "dashboard/home.html"
    context_object_name = "posts"
    paginate_by = 15

    def get_queryset(self):
        score = Vote.objects.filter(post=OuterRef("pk")).values("post").annotate(s=Sum("value")).values("s")
        qs = (Post.objects.filter(status=Post.Status.APPROVED).select_related("author")
              .annotate(score=Coalesce(Subquery(score), 0)))
        g = self.request.GET
        if g.get("cat") in Post.Category.values:
            qs = qs.filter(category=g["cat"])
        if q := g.get("q", "").strip():
            qs = qs.filter(Q(title__icontains=q) | Q(body__icontains=q) | Q(location_tag__icontains=q))
        sort = g.get("sort")
        if sort == "top":
            return qs.filter(score__gte=3).order_by("-score", "-created_at")
        if sort == "recent":
            return qs.order_by("-created_at")
        return qs.order_by("-score", "-created_at")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        posts = list(ctx["posts"])
        votes = dict(Vote.objects.filter(user=self.request.user, post__in=posts).values_list("post_id", "value"))
        nodes = {}
        comments = Comment.objects.filter(post__in=posts).select_related("author").order_by("created_at")
        for c in comments:
            c.child_list = []
            nodes[c.pk] = c
        roots = {p.pk: [] for p in posts}
        counts = Counter()
        for c in nodes.values():
            counts[c.post_id] += 1
            if c.parent_id in nodes:
                nodes[c.parent_id].child_list.append(c)
            else:
                roots[c.post_id].append(c)
        for p in posts:
            p.user_vote = votes.get(p.pk, 0)
            p.comment_count = counts[p.pk]
            p.root_comments = roots[p.pk]
        ctx["posts"] = posts
        ctx["active_cat"] = self.request.GET.get("cat", "")
        ctx["active_sort"] = self.request.GET.get("sort", "")
        ctx["q"] = self.request.GET.get("q", "")
        params = self.request.GET.copy()
        params.pop("page", None)
        ctx["qs"] = ("&" + params.urlencode()) if params else ""
        return ctx


class AdminDashboardView(AdminRequiredMixin, TemplateView):
    template_name = "dashboard/admin_panel.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        q = self.request.GET.get("q", "").strip()
        pending = Post.objects.filter(status=Post.Status.PENDING).select_related("author").order_by("created_at")
        if q:
            pending = pending.filter(Q(title__icontains=q) | Q(body__icontains=q) | Q(location_tag__icontains=q) | Q(author__email__icontains=q))
        counts = dict(Post.objects.values_list("status").annotate(n=Count("id")))
        ctx.update(
            q=q, pending=pending,
            kpis=[
                ("Pending review", counts.get("PENDING", 0), "hourglass-split", "warning"),
                ("Approved posts", counts.get("APPROVED", 0), "check-circle", "success"),
                ("Rejected posts", counts.get("REJECTED", 0), "x-circle", "danger"),
                ("Students", User.objects.filter(role=User.Role.STUDENT).count(), "people", "primary"),
                ("Votes cast", Vote.objects.count(), "hand-thumbs-up", "info"),
                ("Comments", Comment.objects.count(), "chat-left-text", "secondary"),
            ],
            recent=Post.objects.exclude(status=Post.Status.PENDING).select_related("author").order_by("-reviewed_at")[:8],
        )
        return ctx


class ModeratePostView(AdminRequiredMixin, View):
    @transaction.atomic
    def post(self, request, pk, action):
        if action not in ("approve", "reject"):
            raise Http404

        lock_actor(request, self.required_role)
        pending = Post.objects.filter(pk=pk, status=Post.Status.PENDING)
        post = get_object_or_404(pending.select_for_update())

        post.status = (
            Post.Status.APPROVED
            if action == "approve"
            else Post.Status.REJECTED
        )

        if not pending.update(status=post.status, reviewed_at=timezone.now()):
            raise Http404

        messages.success(
            request,
            f"“{post.title}” {post.get_status_display().lower()}."
        )

        return redirect("dashboard:admin_panel")


class SubmitPostView(StudentRequiredMixin, View):
    @transaction.atomic
    def post(self, request):
        form = SubmissionCreateForm(request.POST)
        if not form.is_valid():
            return render(request, "dashboard/submission_form.html", {
                "form": form, "creating_submission": True,
                "retry_submission_key": uuid4() if form.has_error("submission_key") else None,
            }, status=400)

        actor = lock_actor(request, self.required_role)
        _, created = Post.objects.get_or_create(
            author=actor,
            submission_key=form.cleaned_data["submission_key"],
            defaults={field: form.cleaned_data[field] for field in PostForm.Meta.fields},
        )
        if created:
            messages.success(request, "Submitted. An admin will review it before it appears in the feed.")
        else:
            messages.info(request, "This submission was already received.")
        return redirect(role_home(request.user))


class VoteView(StudentRequiredMixin, View):
    @transaction.atomic
    def post(self, request, pk):
        actor = lock_actor(request, self.required_role)
        post = get_object_or_404(Post.objects.select_for_update(), pk=pk, status=Post.Status.APPROVED)
        form = VoteForm(request.POST)
        if len(request.POST.getlist("value")) != 1 or not form.is_valid():
            return JsonResponse({"error": "Choose an upvote or a downvote."}, status=400)
        value = form.cleaned_data["value"]
        vote = Vote.objects.filter(user=actor, post=post).first()
        if vote and vote.value == value:
            vote.delete()
            current = 0
        else:
            if vote:
                vote.value = value
                vote.save(update_fields=["value"])
            else:
                Vote.objects.create(user=actor, post=post, value=value)
            current = value
        score = post.votes.aggregate(s=Coalesce(Sum("value"), 0))["s"]
        return JsonResponse({"score": score, "user_vote": current})


class CommentView(StudentRequiredMixin, View):
    @transaction.atomic
    def post(self, request, pk):
        actor = lock_actor(request, self.required_role)
        post = get_object_or_404(Post, pk=pk, status=Post.Status.APPROVED)
        parent = None
        if len(request.POST.getlist("parent")) > 1:
            raise Http404
        if parent_id := request.POST.get("parent"):
            try:
                parent_id = int(parent_id)
            except ValueError:
                raise Http404 from None
            parent = get_object_or_404(Comment, pk=parent_id, post=post)
        form = CommentForm(request.POST)
        if form.is_valid():
            Comment.objects.create(post=post, author=actor, parent=parent, body=form.cleaned_data["body"])
            messages.success(request, "Comment posted.")
        else:
            messages.error(request, form.errors["body"][0])
        return redirect(f"{reverse('dashboard:home')}#post-{post.pk}")


class MySubmissionsView(StudentRequiredMixin, ListView):
    template_name = "dashboard/my_submissions.html"
    context_object_name = "posts"
    paginate_by = 20

    def get_queryset(self):
        return Post.objects.filter(author=self.request.user)


class PendingSubmissionMutationMixin(StudentRequiredMixin):
    http_method_names = ["get", "head", "post", "options"]

    def get_queryset(self):
        return Post.objects.filter(author=self.request.user, status=Post.Status.PENDING)

    def get_object(self, queryset=None):
        if self.request.method == "POST":
            queryset = self.get_queryset().select_for_update()
        return super().get_object(queryset)

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        lock_actor(request, self.required_role)
        return super().post(request, *args, **kwargs)


class SubmissionUpdateView(PendingSubmissionMutationMixin, UpdateView):
    model = Post
    form_class = PostForm
    template_name = "dashboard/submission_form.html"
    success_url = reverse_lazy("dashboard:my_submissions")

    def form_valid(self, form):
        fields = {field: form.cleaned_data[field] for field in PostForm.Meta.fields}
        if not self.get_queryset().filter(pk=self.object.pk).update(**fields):
            raise Http404
        messages.success(self.request, "Submission updated. It remains pending admin review.")
        return HttpResponseRedirect(self.get_success_url())


class SubmissionDeleteView(PendingSubmissionMutationMixin, DeleteView):
    model = Post
    form_class = SubmissionDeleteForm
    template_name = "dashboard/submission_confirm_delete.html"
    success_url = reverse_lazy("dashboard:my_submissions")

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, "Pending submission deleted.")
        return response
