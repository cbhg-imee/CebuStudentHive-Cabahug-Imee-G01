import re
from io import StringIO

from django.contrib.auth.models import Permission
from django.core.management import CommandError, call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from accounts.models import User

from .models import Comment, Post, Vote


class DashboardAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.student = User.objects.create_user("student@example.com")
        cls.other = User.objects.create_user("other@example.com")
        cls.admin = User.objects.create_user("admin@example.com", role=User.Role.ADMIN)
        cls.pending = Post.objects.create(
            author=cls.student, title="Private student submission",
            category=Post.Category.STUDY, body="Waiting for moderator review.",
        )
        cls.approved = Post.objects.create(
            author=cls.other, title="Public student post", category=Post.Category.STUDY,
            body="Approved student submission.", status=Post.Status.APPROVED,
        )

    def test_anonymous_users_are_redirected_from_protected_endpoints(self):
        routes = (
            ("get", "home", []), ("get", "my_submissions", []), ("get", "admin_panel", []),
            ("get", "edit_submission", [self.pending.pk]), ("get", "delete_submission", [self.pending.pk]),
            ("post", "submit", []), ("post", "edit_submission", [self.pending.pk]),
            ("post", "delete_submission", [self.pending.pk]),
            ("post", "moderate", [self.pending.pk, "approve"]),
            ("post", "vote", [self.approved.pk]), ("post", "comment", [self.approved.pk]),
        )
        for method, name, args in routes:
            with self.subTest(method=method, name=name):
                url = reverse(f"dashboard:{name}", args=args)
                self.assertRedirects(getattr(self.client, method)(url), f"{reverse('accounts:login')}?next={url}")

    def test_admin_is_denied_student_feed_mutations_and_submit_modal(self):
        self.client.force_login(self.admin)
        page = self.client.get(reverse("dashboard:admin_panel"))
        self.assertNotContains(page, 'id="submitModal"')
        for name, data in (("vote", {"value": 1}), ("comment", {"body": "A comment"})):
            with self.subTest(name=name):
                url = reverse(f"dashboard:{name}", args=[self.approved.pk])
                self.assertEqual(self.client.post(url, data).status_code, 403)
        self.assertFalse(Vote.objects.exists())
        self.assertFalse(Comment.objects.exists())

    def test_non_owner_cannot_see_or_change_pending_submission(self):
        self.client.force_login(self.other)
        self.assertNotContains(self.client.get(reverse("dashboard:my_submissions")), self.pending.title)
        self.assertNotContains(self.client.get(reverse("dashboard:home")), self.pending.title)
        for name, data in (
            ("edit_submission", {"title": "Forged title"}), ("delete_submission", {"confirm": "true"}),
        ):
            url = reverse(f"dashboard:{name}", args=[self.pending.pk])
            self.assertEqual(self.client.get(url).status_code, 404)
            self.assertEqual(self.client.post(url, data).status_code, 404)
        self.pending.refresh_from_db()
        self.assertEqual(self.pending.title, "Private student submission")

    def test_http_methods_cannot_mutate_the_feed_or_moderate(self):
        self.client.force_login(self.student)
        for name, args in (("submit", []), ("vote", [self.approved.pk]), ("comment", [self.approved.pk])):
            url = reverse(f"dashboard:{name}", args=args)
            for method in ("get", "put", "delete"):
                with self.subTest(name=name, method=method):
                    self.assertEqual(getattr(self.client, method)(url).status_code, 405)
        self.client.force_login(self.admin)
        url = reverse("dashboard:moderate", args=[self.pending.pk, "approve"])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.put(url).status_code, 405)
        self.pending.refresh_from_db()
        self.assertEqual(self.pending.status, Post.Status.PENDING)
        self.assertEqual(Post.objects.count(), 2)
        self.assertFalse(Vote.objects.exists())
        self.assertFalse(Comment.objects.exists())

    def test_post_actions_require_csrf_even_with_cookie_present(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.student)
        self.assertEqual(client.get(reverse("dashboard:home")).status_code, 200)
        for name, args in (
            ("submit", []), ("edit_submission", [self.pending.pk]), ("delete_submission", [self.pending.pk]),
            ("vote", [self.approved.pk]), ("comment", [self.approved.pk]),
        ):
            with self.subTest(name=name):
                self.assertEqual(client.post(reverse(f"dashboard:{name}", args=args)).status_code, 403)
        client.force_login(self.admin)
        self.assertEqual(client.post(
            reverse("dashboard:moderate", args=[self.pending.pk, "approve"]),
        ).status_code, 403)
        self.pending.refresh_from_db()
        self.assertEqual(self.pending.status, Post.Status.PENDING)
        self.assertEqual(Post.objects.count(), 2)
        self.assertFalse(Vote.objects.exists())
        self.assertFalse(Comment.objects.exists())

    def test_vote_accepts_rendered_csrf_token_and_rejects_other_origin(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.student)
        page = client.get(reverse("dashboard:home"))
        self.assertTrue(page.cookies["csrftoken"]["httponly"])
        token = re.search(rb'name="csrfmiddlewaretoken" value="([^"]+)"', page.content)
        self.assertIsNotNone(token)
        header = {"HTTP_X_CSRFTOKEN": token[1].decode()}
        url = reverse("dashboard:vote", args=[self.approved.pk])
        self.assertEqual(client.post(url, {"value": 1}, HTTP_ORIGIN="https://other.example", **header).status_code, 403)
        self.assertFalse(Vote.objects.exists())
        self.assertEqual(client.post(url, {"value": 1}, **header).json(), {"score": 1, "user_vote": 1})

    def test_comment_rejects_malformed_or_cross_post_reply_parent(self):
        parent = Comment.objects.create(post=self.pending, author=self.other, body="Private parent")
        self.client.force_login(self.student)
        url = reverse("dashboard:comment", args=[self.approved.pk])
        for parent_id in ("invalid", parent.pk):
            with self.subTest(parent_id=parent_id):
                self.assertEqual(self.client.post(url, {"parent": parent_id, "body": "A reply"}).status_code, 404)
        self.assertEqual(Comment.objects.count(), 1)
        self.assertRedirects(self.client.post(url, {"body": "A valid comment"}), f"/dashboard/#post-{self.approved.pk}")
        self.assertEqual(Comment.objects.get(post=self.approved).author, self.student)

    def test_feed_escapes_post_and_comment_content(self):
        Post.objects.filter(pk=self.approved.pk).update(title="<em>Visible text</em>")
        Comment.objects.create(post=self.approved, author=self.other, body="<em>Literal comment</em>")
        self.client.force_login(self.student)
        page = self.client.get(reverse("dashboard:home"))
        self.assertContains(page, "&lt;em&gt;Visible text&lt;/em&gt;")
        self.assertContains(page, "&lt;em&gt;Literal comment&lt;/em&gt;")


class StaffContentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.superuser = User.objects.create_superuser("superuser@example.com")
        cls.student = User.objects.create_user("student@example.com")
        cls.post = Post.objects.create(
            author=cls.student, title="Reviewed post", body="A reviewed student post.",
            category=Post.Category.STUDY, status=Post.Status.APPROVED,
        )
        cls.vote = Vote.objects.create(post=cls.post, user=cls.student, value=1)
        cls.comment = Comment.objects.create(post=cls.post, author=cls.student, body="A comment")

    def test_even_superusers_cannot_bypass_submission_workflow_in_staff_site(self):
        self.client.force_login(self.superuser)
        change_url = reverse("admin:dashboard_post_change", args=[self.post.pk])
        self.assertEqual(self.client.get(change_url).status_code, 200)
        self.assertEqual(self.client.post(change_url, {"status": Post.Status.REJECTED}).status_code, 403)
        self.assertEqual(self.client.post(reverse("admin:dashboard_post_add")).status_code, 403)
        self.assertEqual(
            self.client.post(reverse("admin:dashboard_post_delete", args=[self.post.pk]), {"post": "yes"}).status_code, 403,
        )
        self.assertEqual(self.client.post(reverse("admin:dashboard_post_changelist"), {
            "action": "delete_selected", "_selected_action": self.post.pk, "post": "yes",
        }).status_code, 200)
        self.post.refresh_from_db()
        self.assertEqual(self.post.status, Post.Status.APPROVED)

    def test_staff_cannot_fabricate_votes_or_comments_and_can_remove_them(self):
        self.client.force_login(self.superuser)
        for model, existing in (("vote", self.vote), ("comment", self.comment)):
            with self.subTest(model=model):
                self.assertEqual(self.client.post(reverse(f"admin:dashboard_{model}_add")).status_code, 403)
                self.assertEqual(
                    self.client.post(reverse(f"admin:dashboard_{model}_change", args=[existing.pk])).status_code, 403,
                )
                self.assertEqual(
                    self.client.post(
                        reverse(f"admin:dashboard_{model}_delete", args=[existing.pk]), {"post": "yes"},
                    ).status_code, 302,
                )
                self.assertFalse(type(existing).objects.filter(pk=existing.pk).exists())

    def test_staff_comment_removal_requires_permission_and_csrf(self):
        staff = User.objects.create_user("staff@example.com", role=User.Role.ADMIN, is_staff=True)
        url = reverse("admin:dashboard_comment_delete", args=[self.comment.pk])
        self.client.force_login(staff)
        self.assertEqual(self.client.post(url, {"post": "yes"}).status_code, 403)

        staff.user_permissions.add(Permission.objects.get(content_type__app_label="dashboard", codename="delete_comment"))
        protected_client = Client(enforce_csrf_checks=True)
        protected_client.force_login(staff)
        self.assertEqual(protected_client.post(url, {"post": "yes"}).status_code, 403)
        self.assertTrue(Comment.objects.filter(pk=self.comment.pk).exists())
        self.assertEqual(self.client.post(url, {"post": "yes"}).status_code, 302)
        self.assertFalse(Comment.objects.filter(pk=self.comment.pk).exists())

    @override_settings(DEBUG=False)
    def test_demo_seeder_refuses_production_mode(self):
        with self.assertRaisesMessage(CommandError, "only be seeded with DEBUG=True"):
            call_command("seed_hive", stdout=StringIO())
        self.assertEqual(User.objects.count(), 2)
        self.assertEqual(Post.objects.count(), 1)

    @override_settings(DEBUG=True)
    def test_demo_seeder_creates_no_usable_password(self):
        call_command("seed_hive", stdout=StringIO())
        demo = User.objects.get(email="demo.student@example.com")
        self.assertFalse(demo.has_usable_password())
