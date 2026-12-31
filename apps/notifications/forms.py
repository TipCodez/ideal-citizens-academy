from django import forms
from django.utils import timezone

from .models import Notice


class NoticeForm(forms.ModelForm):
    class Meta:
        model = Notice
        fields = ("school", "kind", "audience", "title", "body", "event_at", "venue")
        labels = {"kind": "Type", "body": "Message", "event_at": "Event date and time"}
        help_texts = {
            "body": "Everyone in the audience can read this message. Leave out private student details.",
            "event_at": "Required for events. Use Ghana local time.",
            "venue": "Required for events. Enter the meeting place or online location.",
        }
        widgets = {
            "body": forms.Textarea(attrs={"rows": 6}),
            "event_at": forms.DateTimeInput(format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"}),
        }

    def __init__(self, *args, schools, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["school"].queryset = schools
        if schools.count() == 1:
            self.initial["school"] = schools.first()
        for field in self.fields.values():
            field.widget.attrs["class"] = "ica-input"

    def clean(self):
        data = super().clean()
        if data.get("kind") == Notice.Kind.EVENT:
            if not data.get("event_at") or data["event_at"] <= timezone.now():
                self.add_error("event_at", "Choose a future date and time.")
            if not data.get("venue"):
                self.add_error("venue", "Enter the event location.")
        else:
            data.update(event_at=None, venue="")
        return data
