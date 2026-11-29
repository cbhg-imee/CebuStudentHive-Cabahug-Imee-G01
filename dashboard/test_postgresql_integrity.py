from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from threading import Barrier
from time import monotonic, sleep
from unittest import skipUnless

from django.conf import settings
from django.db import connection, connections, transaction
from django.test import Client, TransactionTestCase
from django.urls import reverse

from accounts.models import User

from .models import Post, Vote


local_postgresql = (
    settings.SETTINGS_MODULE == "cebustudenthive.settings_test_postgresql" and connection.vendor == "postgresql"
)


@skipUnless(local_postgresql, "Requires the disposable local PostgreSQL test profile")
class PostgreSQLIntegrityTests(TransactionTestCase):
    databases = {"default"} if local_postgresql else set()

    def setUp(self):
        self.student = User.objects.create_user("student@example.com")
        self.reviewer = User.objects.create_user("reviewer@example.com", role=User.Role.ADMIN)
        self.fields = {"title": "Study room", "body": "A quiet place to study", "category": Post.Category.STUDY}

    def post_while_review_commits(self, post, competing_user, url, data):
        competing_client = Client()
        competing_client.force_login(competing_user)
        reviewer_client = Client()
        reviewer_client.force_login(self.reviewer)
        backend_pids = Queue()

        def submit_mutation():
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_backend_pid()")
                    backend_pids.put(cursor.fetchone()[0])
                return competing_client.post(url, data).status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                decision = reviewer_client.post(reverse("dashboard:moderate", args=[post.pk, "approve"]))
                self.assertEqual(decision.status_code, 302)
                pending_response = pool.submit(submit_mutation)
                pid = backend_pids.get(timeout=10)
                deadline = monotonic() + 10
                with connection.cursor() as cursor:
                    while True:
                        cursor.execute("SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))", [pid])
                        if cursor.fetchone()[0]:
                            break
                        self.assertFalse(pending_response.done(), "Competing request finished before review committed")
                        self.assertLess(monotonic(), deadline, "Competing request never waited for the review")
                        sleep(0.01)
            return pending_response.result(timeout=10)

    def test_edit_waits_for_review_and_leaves_reviewed_post_intact(self):
        post = Post.objects.create(author=self.student, **self.fields)
        url = reverse("dashboard:edit_submission", args=[post.pk])
        response = self.post_while_review_commits(post, self.student, url, {**self.fields, "title": "Changed title"})
        self.assertEqual(response, 404)
        post.refresh_from_db()
        self.assertEqual((post.status, post.title), (Post.Status.APPROVED, self.fields["title"]))
        self.assertIsNotNone(post.reviewed_at)

    def test_delete_waits_for_review_and_leaves_reviewed_post_intact(self):
        post = Post.objects.create(author=self.student, **self.fields)
        url = reverse("dashboard:delete_submission", args=[post.pk])
        self.assertEqual(self.post_while_review_commits(post, self.student, url, {"confirm": "true"}), 404)
        post.refresh_from_db()
        self.assertEqual(post.status, Post.Status.APPROVED)

    def test_competing_review_waits_and_preserves_first_decision(self):
        post = Post.objects.create(author=self.student, **self.fields)
        other_reviewer = User.objects.create_user("other-reviewer@example.com", role=User.Role.ADMIN)
        url = reverse("dashboard:moderate", args=[post.pk, "reject"])
        self.assertEqual(self.post_while_review_commits(post, other_reviewer, url, {}), 404)
        post.refresh_from_db()
        self.assertEqual(post.status, Post.Status.APPROVED)

    def test_simultaneous_votes_toggle_sequentially(self):
        post = Post.objects.create(author=self.student, status=Post.Status.APPROVED, **self.fields)
        url = reverse("dashboard:vote", args=[post.pk])
        start = Barrier(2, timeout=10)
        clients = [Client(), Client()]
        for client in clients:
            client.force_login(self.student)

        def vote(client):
            try:
                start.wait()
                return client.post(url, {"value": 1}).json()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(vote, clients, timeout=20))
        self.assertCountEqual(responses, [{"score": 1, "user_vote": 1}, {"score": 0, "user_vote": 0}])
        self.assertFalse(Vote.objects.filter(post=post, user=self.student).exists())
