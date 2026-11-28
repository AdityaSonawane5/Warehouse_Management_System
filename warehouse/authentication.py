from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import AuthenticationFailed


class VersionedJWTAuthentication(JWTAuthentication):
    """JWT authentication that validates active status and token_version."""

    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        if not user.is_active:
            raise AuthenticationFailed("User account is disabled.", code="user_inactive")
        token_version = validated_token.get("tv")
        if token_version != user.token_version:
            raise AuthenticationFailed(
                "Session has been invalidated. Please sign in again.",
                code="token_revoked",
            )
        return user
