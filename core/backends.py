from django.contrib.auth import get_user_model
from django.contrib.auth.backends import AllowAllUsersModelBackend
from django.db.models import Q


class EmailBackend(AllowAllUsersModelBackend):
    """Sign in with email address (or username, for staff accounts like gbntadmin).

    Inactive accounts with the right password are returned so the login form can
    say "awaiting approval" instead of "wrong password" (and so django-axes doesn't
    count a pending member's correct password as a failed attempt). They are still
    never logged in: the form refuses them, and get_user() drops their sessions.
    """

    def authenticate(self, request, username=None, password=None, **kwargs):
        if not username or not password:
            return None
        User = get_user_model()
        ident = username.strip()
        user = User.objects.filter(Q(email__iexact=ident) | Q(username__iexact=ident)).order_by("id").first()
        if user is None:
            User().set_password(password)  # same timing as a real check
            return None
        if user.check_password(password):
            return user
        return None

    def get_user(self, user_id):
        user = super().get_user(user_id)
        return user if user and user.is_active else None
