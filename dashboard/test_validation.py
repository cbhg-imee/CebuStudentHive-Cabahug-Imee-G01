from uuid import UUID, uuid4

from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User

from .models import Comment, Post, Vote


class SubmissionValidationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.student = User.objects.create_user("student@example.com")
        cls.post = Post.objects.create(
            author=cls.student, title="Original title", body="Original description", category=Post.Category.STUDY,
        )

    def setUp(self):
        self.client.force_login(self.student)
        self.payload = {
            "title": "Entered submission title", "body": "This field should be retained.",
            "category": Post.Category.STUDY, "submission_key": uuid4(),
        }

    def test_invalid_create_preserves_input_key_and_visible_errors(self):
        url = reverse("dashboard:submit")
        invalid = {**self.payload, "category": "UNKNOWN", "location_tag": "x" * 101}
        response = self.client.post(url, invalid)
        self.assertContains(response, "Select a valid choice.", status_code=400)
        self.assertContains(response, "Ensure this value has at most 100 characters", status_code=400)
        self.assertContains(response, self.payload["title"], status_code=400)
        self.assertContains(response, self.payload["body"], status_code=400)
        self.assertContains(response, f'value="{self.payload["submission_key"]}"', status_code=400)
        self.assertEqual(Post.objects.count(), 1)
        saved = self.client.post(url, self.payload, follow=True)
        self.assertContains(saved, "Submitted. An admin will review it before it appears in the feed.")
        replayed = self.client.post(url, self.payload, follow=True)
        self.assertContains(replayed, "This submission was already received.")
        self.assertEqual(Post.objects.count(), 2)

    def test_invalid_replay_key_is_replaced_on_the_retry_form(self):
        url = reverse("dashboard:submit")
        response = self.client.post(url, {**self.payload, "submission_key": "invalid"})
        self.assertContains(response, "The submission reference was invalid.", status_code=400)
        key = response.context["retry_submission_key"]
        self.assertIsInstance(key, UUID)
        self.assertContains(response, f'name="submission_key" value="{key}"', status_code=400)
        self.assertEqual(Post.objects.count(), 1)
        self.assertRedirects(self.client.post(url, {**self.payload, "submission_key": key}), reverse("dashboard:home"))
        self.assertTrue(Post.objects.filter(author=self.student, submission_key=key).exists())

    def test_required_whitespace_and_maximum_lengths_are_enforced(self):
        url = reverse("dashboard:submit")
        response = self.client.post(url, {**self.payload, "title": "   ", "body": "x" * 2001, "category": ""})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(set(response.context["form"].errors), {"title", "body", "category"})
        self.assertContains(response, "Ensure this value has at most 2000 characters", status_code=400)
        self.assertEqual(Post.objects.count(), 1)

    def test_invalid_edit_keeps_the_bound_values_and_database_unchanged(self):
        response = self.client.post(reverse("dashboard:edit_submission", args=[self.post.pk]), {
            "title": "Edited title", "body": "short", "category": Post.Category.STUDY,
        })
        self.assertContains(response, "Description must be at least 10 characters long.")
        self.assertContains(response, "Edited title")
        self.post.refresh_from_db()
        self.assertEqual(self.post.title, "Original title")

    @override_settings(DEBUG=False)
    def test_invalid_or_missing_submission_ids_return_the_branded_404(self):
        for pk in ("not-a-number", 0, self.post.pk + 100, "9" * 30):
            with self.subTest(pk=pk):
                response = self.client.get(f"/dashboard/submissions/{pk}/edit/")
                self.assertContains(response, "Page not found", status_code=404)
                self.assertTemplateUsed(response, "404.html")


class FeedValidationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.student = User.objects.create_user("student@example.com")
        cls.approved = Post.objects.create(
            author=cls.student, title="Approved post", body="Approved description",
            category=Post.Category.STUDY, status=Post.Status.APPROVED,
        )

    def setUp(self):
        self.client.force_login(self.student)

    def test_comment_rejects_missing_whitespace_and_overlong_bodies(self):
        url = reverse("dashboard:comment", args=[self.approved.pk])
        for fields, error in (
            ({}, "Write something before posting a comment."),
            ({"body": "   "}, "Write something before posting a comment."),
            ({"body": "x" * 1001}, "Comments must be 1000 characters or fewer."),
        ):
            with self.subTest(error=error):
                self.assertContains(self.client.post(url, fields, follow=True), error)
                self.assertFalse(Comment.objects.exists())

    def test_valid_reply_is_saved_and_confirmed(self):
        parent = Comment.objects.create(post=self.approved, author=self.student, body="A parent comment")
        url = reverse("dashboard:comment", args=[self.approved.pk])
        response = self.client.post(url, {"parent": parent.pk, "body": "  A valid reply  "}, follow=True)
        self.assertContains(response, "Comment posted.")
        self.assertEqual(parent.replies.get().body, "A valid reply")

    def test_vote_rejects_missing_malformed_and_duplicate_values(self):
        url = reverse("dashboard:vote", args=[self.approved.pk])
        for fields in ({}, {"value": " "}, {"value": "0"}, {"value": "1.5"}, {"value": ["-1", "1"]}):
            with self.subTest(fields=fields):
                response = self.client.post(url, fields)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json(), {"error": "Choose an upvote or a downvote."})
        self.assertFalse(Vote.objects.exists())
