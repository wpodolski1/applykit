import re
import unicodedata

from .schemas import Candidate, FieldMetadata, Kind, MappingProposal, ProfileKey

CONSENT = re.compile(
    r"\b(?:consent\w*|privacy|gdpr|marketing|newsletter|declaration|declare|acknowledge|"
    r"terms|policy|agreement|agree|accept|waiver|certify|attest|swear|authorize|rodo|"
    r"zgod\w*|zgadz\w*|oświadcz\w*|akcept\w*|regulamin\w*|prywatno\w*|przetwarzan\w*|potwierdz\w*)\b"
)


def normalized(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join("".join(char if char.isalnum() else " " for char in text).split())


ALIASES = {
    ProfileKey.FIRST_NAME: ("first name", "given name", "imię"),
    ProfileKey.LAST_NAME: ("last name", "family name", "surname", "nazwisko"),
    ProfileKey.EMAIL: ("email", "e-mail", "email address", "adres e-mail"),
    ProfileKey.PHONE: (
        "phone",
        "phone number",
        "telephone",
        "telefon",
        "numer telefonu",
        "telefon komórkowy",
        "numer telefonu komórkowego",
    ),
    ProfileKey.ADDRESS: (
        "address",
        "street address",
        "address line 1",
        "street",
        "adres",
        "adres zamieszkania",
        "ulica",
        "ulica i numer",
        "wiersz adresu 1",
    ),
    ProfileKey.POSTAL_CODE: (
        "postal code",
        "zip",
        "zip code",
        "postcode",
        "kod pocztowy",
    ),
    ProfileKey.CITY: ("city", "miasto", "miejscowość"),
    ProfileKey.COUNTRY: ("country", "kraj"),
    ProfileKey.LINKEDIN: (
        "linkedin",
        "linkedin url",
        "linkedin profile",
        "profil linkedin",
    ),
    ProfileKey.GITHUB: ("github", "github url", "profil github"),
    ProfileKey.SKILLS: (
        "skills",
        "technical skills",
        "umiejętności techniczne",
        "umiejętności",
    ),
    ProfileKey.PROGRAMMING_LANGUAGES: ("programming languages", "języki programowania"),
    ProfileKey.LANGUAGES: ("language skills", "znajomość języków"),
    ProfileKey.EDUCATION: ("education", "wykształcenie"),
    ProfileKey.EXPERIENCE: ("work experience", "doświadczenie zawodowe"),
    ProfileKey.AVAILABILITY: ("availability", "dostępność"),
    ProfileKey.NOTICE_PERIOD: ("notice period", "okres wypowiedzenia"),
    ProfileKey.CONTRACT_TYPE: ("contract type", "rodzaj umowy"),
    ProfileKey.COMPENSATION: ("expected compensation", "oczekiwane wynagrodzenie"),
    ProfileKey.WORK_ARRANGEMENT: ("work arrangement", "tryb pracy"),
    ProfileKey.EMPLOYMENT_SCHEDULE: ("employment schedule", "wymiar etatu"),
}
KEY_BY_LABEL = {
    normalized(label): key for key, labels in ALIASES.items() for label in labels
}


def deterministic(field: FieldMetadata, profile: Candidate) -> MappingProposal | None:
    if field.kind in {Kind.FILE, Kind.UNSUPPORTED} or not field.label:
        return None
    label = normalized(field.label)
    candidates = [
        f"faq.{name}"
        for name, faq in profile.faq.items()
        if faq.approved and normalized(faq.question) == label
    ]
    key = KEY_BY_LABEL.get(label)
    if key and field.kind != Kind.CHECKBOX:
        candidates.append(key.value)
    if len(candidates) != 1:
        return None
    return MappingProposal(
        field_id=field.id, profile_key=candidates[0], review_required=False
    )
