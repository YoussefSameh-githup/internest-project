"""Countries a company can pick as its country of commercial registration (part of its verified identity)."""
from django.utils.translation import gettext_lazy

OTHER_COUNTRY = "XX"

# Registration countries offered at onboarding (ISO 3166-1 alpha-2). Anything else → "Other" (the company types it).
COUNTRY_CHOICES = [
    ("EG", gettext_lazy("Egypt")),
    ("SA", gettext_lazy("Saudi Arabia")), ("AE", gettext_lazy("United Arab Emirates")), ("QA", gettext_lazy("Qatar")),
    ("KW", gettext_lazy("Kuwait")), ("BH", gettext_lazy("Bahrain")), ("OM", gettext_lazy("Oman")), ("JO", gettext_lazy("Jordan")),
    ("GB", gettext_lazy("United Kingdom")), ("DE", gettext_lazy("Germany")), ("FR", gettext_lazy("France")),
    ("NL", gettext_lazy("Netherlands")), ("ES", gettext_lazy("Spain")), ("IT", gettext_lazy("Italy")),
    ("US", gettext_lazy("United States")), ("CA", gettext_lazy("Canada")),
    ("XX", gettext_lazy("Other")),
]
