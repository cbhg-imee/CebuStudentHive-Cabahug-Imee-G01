from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, connection, transaction
from django.test import RequestFactory, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from accounts.models import User

from .forms import PostForm
from .models import Comment, Post, Vote
from .views import SubmissionUpdateView


class SubmissionIntegrityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("owner@example.com")
        cls.other = User.objects.create_user("other@example.com")
        cls.admin = User.objects.create_user("admin@example.com", role=User.Role.ADMIN)
        cls.fields = {"title": "Study room", "body": "A quiet place to study", "category": Post.Category.STUDY}
        cls.post = Post.objects.create(author=cls.owner, **cls.fields)

    def test_database_rejects_invalid_post_choices(self):
        for field in ("category", "status"):
            with self.subTest(field=field), self.assertRaises(IntegrityError), transaction.atomic():
                Post.objects.filter(pk=self.post.pk).update(**{field: "UNKNOWN"})

    def test_replayed_submission_redirects_without_creating_or_changing_a_post(self):
        self.client.force_login(self.owner)
        url = reverse("dashboard:submit")
        home = reverse("dashboard:home")
        first_form = self.client.get(home).context["submit_form"]
        first_key = first_form["submission_key"].value()
        self.assertRedirects(self.client.post(url, {**self.fields, "submission_key": first_key}), home)
        self.assertRedirects(
            self.client.post(url, {**self.fields, "title": "Changed retry", "submission_key": first_key}), home,
        )
        self.assertEqual(Post.objects.get(submission_key=first_key).title, self.fields["title"])
        self.assertEqual(Post.objects.filter(author=self.owner).count(), 2)

        second_key = self.client.get(home).context["submit_form"]["submission_key"].value()
        self.assertNotEqual(second_key, first_key)
        self.assertRedirects(self.client.post(url, {**self.fields, "submission_key": second_key}), home)
        self.assertEqual(Post.objects.filter(author=self.owner, title=self.fields["title"]).count(), 3)

    def test_database_enforces_submission_key_per_author(self):
        key = uuid4()
        Post.objects.create(author=self.owner, submission_key=key, **self.fields)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Post.objects.create(author=self.owner, submission_key=key, **self.fields)
        Post.objects.create(author=self.other, submission_key=key, **self.fields)

    def test_reviewed_owner_posts_reject_edit_and_confirmed_delete_post(self):
        self.client.force_login(self.owner)
        for status in (Post.Status.APPROVED, Post.Status.REJECTED):
            Post.objects.filter(pk=self.post.pk).update(status=status, reviewed_at=timezone.now())
            with self.subTest(status=status):
                edit_url = reverse("dashboard:edit_submission", args=[self.post.pk])
                delete_url = reverse("dashboard:delete_submission", args=[self.post.pk])
                self.assertEqual(self.client.post(edit_url, {**self.fields, "title": "New title"}).status_code, 404)
                self.assertEqual(self.client.post(delete_url, {"confirm": "true"}).status_code, 404)
                self.post.refresh_from_db()
                self.assertEqual(self.post.title, self.fields["title"])
                self.assertEqual(self.post.status, status)

    def test_edit_rechecks_pending_status_at_write(self):
        self.client.force_login(self.owner)
        post = self.post
        original_clean = PostForm.clean

        def review_after_lookup(form):
            Post.objects.filter(pk=post.pk).update(status=Post.Status.APPROVED, reviewed_at=timezone.now())
            return original_clean(form)

        with patch.object(PostForm, "clean", review_after_lookup):
            response = self.client.post(
                reverse("dashboard:edit_submission", args=[post.pk]), {**self.fields, "title": "New title"},
            )
        self.assertEqual(response.status_code, 404)
        post.refresh_from_db()
        self.assertEqual(post.title, self.fields["title"])

    def test_delete_requires_affirmative_post_and_preserves_cascades(self):
        self.client.force_login(self.owner)
        url = reverse("dashboard:delete_submission", args=[self.post.pk])
        comment = Comment.objects.create(post=self.post, author=self.owner, body="A root comment")
        Comment.objects.create(post=self.post, author=self.other, parent=comment, body="A reply")
        Vote.objects.create(post=self.post, user=self.other, value=1)

        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertContains(self.client.post(url), "Confirm deletion before continuing.")
        self.assertEqual(self.client.delete(url).status_code, 405)
        self.assertTrue(Post.objects.filter(pk=self.post.pk).exists())
        self.assertRedirects(self.client.post(url, {"confirm": "true"}), reverse("dashboard:my_submissions"))
        self.assertFalse(Post.objects.filter(pk=self.post.pk).exists())
        self.assertFalse(Comment.objects.filter(post_id=self.post.pk).exists())
        self.assertFalse(Vote.objects.filter(post_id=self.post.pk).exists())

    def test_confirmed_delete_is_scoped_to_owner(self):
        self.client.force_login(self.other)
        url = reverse("dashboard:delete_submission", args=[self.post.pk])
        self.assertEqual(self.client.post(url, {"confirm": "true"}).status_code, 404)
        self.assertTrue(Post.objects.filter(pk=self.post.pk).exists())

    def test_delete_rejects_invalid_confirmation_values(self):
        self.client.force_login(self.owner)
        url = reverse("dashboard:delete_submission", args=[self.post.pk])
        invalid_requests = (
            {},
            {"confirm": ""},
            {"confirm": "no"},
            {"confirm": "false"},
            {"confirm": "0"},
            {"confirm": "yes"},
            {"confirm": "TRUE"},
            {"confirm": " true "},
            {"confirm": ["no", "true"]},
            {"confirm": ["true", "true"]},
        )
        for data in invalid_requests:
            with self.subTest(data=data):
                response = self.client.post(url, data)
                self.assertContains(response, "Confirm deletion before continuing.")
                self.assertTrue(Post.objects.filter(pk=self.post.pk).exists())

    def test_confirmation_page_requires_post_even_with_affirmative_query_parameter(self):
        self.client.force_login(self.owner)
        url = reverse("dashboard:delete_submission", args=[self.post.pk])
        response = self.client.get(url, {"confirm": "true"})
        self.assertContains(response, 'name="confirm" value="true"')
        self.assertTrue(Post.objects.filter(pk=self.post.pk).exists())

        self.assertRedirects(self.client.post(url, {"confirm": "true"}), reverse("dashboard:my_submissions"))
        self.assertFalse(Post.objects.filter(pk=self.post.pk).exists())

    def test_role_is_rechecked_when_a_request_has_a_stale_user(self):
        url = reverse("dashboard:edit_submission", args=[self.post.pk])
        request = RequestFactory().post(url, {**self.fields, "title": "New title"})
        request.user = self.owner
        User.objects.filter(pk=self.owner.pk).update(role=User.Role.ADMIN)
        with self.assertRaises(PermissionDenied):
            SubmissionUpdateView.as_view()(request, pk=self.post.pk)
        self.post.refresh_from_db()
        self.assertEqual(self.post.title, self.fields["title"])

    def test_moderation_rejects_second_request_after_rejection(self):
        self.client.force_login(self.admin)
        self.assertRedirects(
            self.client.post(reverse("dashboard:moderate", args=[self.post.pk, "reject"])),
            reverse("dashboard:admin_panel"),
        )
        self.post.refresh_from_db()
        first_review = self.post.reviewed_at
        self.assertIsNotNone(first_review)
        self.assertEqual(self.client.post(reverse("dashboard:moderate", args=[self.post.pk, "approve"])).status_code, 404)
        self.post.refresh_from_db()
        self.assertEqual((self.post.status, self.post.reviewed_at), (Post.Status.REJECTED, first_review))

    def test_database_rejects_invalid_vote_and_duplicate_voter(self):
        Vote.objects.create(user=self.owner, post=self.post, value=1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Vote.objects.create(user=self.owner, post=self.post, value=-1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Vote.objects.create(user=self.other, post=self.post, value=0)

    def test_vote_change_rolls_back_if_score_calculation_fails(self):
        self.post.status = Post.Status.APPROVED
        self.post.save(update_fields=["status"])
        vote = Vote.objects.create(user=self.owner, post=self.post, value=1)
        self.client.force_login(self.owner)
        with patch("dashboard.views.Sum", side_effect=RuntimeError("score unavailable")):
            with self.assertRaisesMessage(RuntimeError, "score unavailable"):
                self.client.post(reverse("dashboard:vote", args=[self.post.pk]), {"value": -1})
        vote.refresh_from_db()
        self.assertEqual(vote.value, 1)

    def test_feed_counts_comments_without_joining_them_to_the_post_query(self):
        self.post.status = Post.Status.APPROVED
        self.post.save(update_fields=["status"])
        root = Comment.objects.create(post=self.post, author=self.owner, body="First comment")
        Comment.objects.create(post=self.post, author=self.other, parent=root, body="Second comment")
        self.client.force_login(self.owner)
        with CaptureQueriesContext(connection) as captured:
            response = self.client.get(reverse("dashboard:home"))
        self.assertContains(response, "2 comments")
        self.assertContains(response, "Second comment")
        post_queries = [query["sql"] for query in captured if 'FROM "dashboard_post"' in query["sql"]]
        self.assertTrue(post_queries)
        self.assertTrue(all('"dashboard_comment"' not in sql for sql in post_queries))
        # The account sidebar still issues its own COUNT for the signed-in user.
        comment_queries = [
            query["sql"] for query in captured
            if 'FROM "dashboard_comment"' in query["sql"] and "COUNT(" not in query["sql"].upper()
        ]
        self.assertEqual(len(comment_queries), 1)
