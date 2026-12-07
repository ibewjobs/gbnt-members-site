from django import forms
from django.contrib.auth import password_validation
from django.contrib.auth.forms import AuthenticationForm

from .models import LOT_RE, Member, split_lots


class EmailAuthenticationForm(AuthenticationForm):
    error_messages = {
        **AuthenticationForm.error_messages,
        "invalid_login": "That email and password don't match an account.",
    }

    def __init__(self, request=None, *args, **kwargs):  # "request" must be named: two_factor looks for it
        super().__init__(request, *args, **kwargs)
        self.fields["username"].label = "Email"
        self.fields["username"].widget.attrs.update({"autocomplete": "email", "autocapitalize": "none"})
        self.fields["password"].help_text = "Your gbnt.us password, not your park member portal password."

    def confirm_login_allowed(self, user):
        if user.is_active:
            return
        member = getattr(user, "member", None)
        if member and member.status == Member.Status.UNVERIFIED:
            # Right password, email not confirmed yet: the login view sends them to the code page
            self.unconfirmed_member = member
            msg = "Please confirm your email address first."
        elif member and member.status == Member.Status.PENDING:
            msg = "Your account is waiting for approval. We'll email you when it's ready."
        else:
            msg = "This account isn't active. Contact us if you think this is a mistake."
        raise forms.ValidationError(msg, code="inactive")


class SignupForm(forms.Form):
    first_name = forms.CharField(max_length=150, help_text="Use the name on your GBNT membership.")
    last_name = forms.CharField(max_length=150)
    email = forms.EmailField(widget=forms.EmailInput(attrs={"autocomplete": "email"}))
    lots = forms.CharField(
        label="Lot number(s)", max_length=200,
        help_text="Have more than one lot? List them all, separated by commas: 1099, 926",
        widget=forms.TextInput(attrs={"placeholder": "e.g. 1099, 926", "inputmode": "text"}),
    )
    password1 = forms.CharField(label="Password", strip=False,
                                widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
                                help_text="At least 8 characters, not too common.")
    password2 = forms.CharField(label="Confirm password", strip=False,
                                widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    # Honeypot: hidden from people, often filled in by bots
    website = forms.CharField(required=False, widget=forms.TextInput(attrs={"tabindex": "-1", "autocomplete": "off"}))

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()

    def clean_lots(self):
        lots = split_lots(self.cleaned_data["lots"])
        for lot in lots:
            if not LOT_RE.match(lot):
                raise forms.ValidationError(f"“{lot}” doesn't look like a lot number. Enter lot numbers like 1099, 926.")
        if not lots:
            raise forms.ValidationError("Enter at least one lot number.")
        if len(lots) > 10:
            raise forms.ValidationError("That's more lots than one account can list. Contact us.")
        return lots

    def clean(self):
        data = super().clean()
        p1, p2 = data.get("password1"), data.get("password2")
        if p1 and p2 and p1 != p2:
            self.add_error("password2", "The two passwords don't match.")
        elif p1:
            from django.contrib.auth.models import User
            probe = User(username=data.get("email", ""), email=data.get("email", ""),
                         first_name=data.get("first_name", ""), last_name=data.get("last_name", ""))
            try:
                password_validation.validate_password(p1, probe)
            except forms.ValidationError as e:
                self.add_error("password1", e)
        return data


class CodeForm(forms.Form):
    code = forms.CharField(label="Code", max_length=6, min_length=6,
                           widget=forms.TextInput(attrs={"inputmode": "numeric", "autocomplete": "one-time-code"}))
