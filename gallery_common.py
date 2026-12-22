"""Shared constants and helpers for wallbing build and tagging scripts."""

import re
import ssl

THUMB_RE = re.compile(r"(_UHD\.jpg|_\d+x\d+\.jpg)", re.IGNORECASE)

SUBJECT_VOCAB = [
    "landscape", "mountain", "ocean", "lake", "river", "forest", "desert",
    "cave", "island", "city", "architecture", "bridge", "castle", "ruins",
    "animal", "bird", "flower", "garden", "farm", "snow", "ice", "aurora",
    "two_animals",
]
SEASONS = ("spring", "summer", "autumn", "winter")
TIMES_OF_DAY = ("dawn", "day", "dusk", "night")
MOODS = ("serene", "dramatic", "vibrant", "cozy", "mystical", "stark")

COUNTRY_ALIASES = {
    "US": "United States",
    "U.S.": "United States",
    "USA": "United States",
    "United States of America": "United States",
    "Hawaii": "United States",
    "UK": "United Kingdom",
    "Czech Republic": "Czechia",
    "Türkiye": "Turkey",
}

CONTINENT_COUNTRIES = {
    "Africa": [
        "Algeria", "Angola", "Botswana", "Cabo Verde", "Cameroon", "Chad", "Egypt",
        "Ethiopia", "Gabon", "Ghana", "Kenya", "Lesotho", "Libya", "Madagascar",
        "Malawi", "Mali", "Mauritania", "Mauritius", "Mayotte", "Morocco",
        "Mozambique", "Namibia", "Niger", "Nigeria", "Rwanda", "Senegal",
        "Seychelles", "South Africa", "Sudan", "Tanzania", "Tunisia", "Uganda",
        "Zambia", "Zimbabwe",
    ],
    "Antarctica": ["Antarctica", "South Georgia and the South Sandwich Islands"],
    "Asia": [
        "Afghanistan", "Armenia", "Azerbaijan", "Bahrain", "Bangladesh", "Bhutan",
        "Brunei", "Cambodia", "China", "Georgia", "Hong Kong", "India", "Indonesia",
        "Iran", "Iraq", "Israel", "Japan", "Jordan", "Kazakhstan", "Kuwait",
        "Kyrgyzstan", "Laos", "Lebanon", "Macau", "Malaysia", "Maldives", "Mongolia",
        "Myanmar", "Nepal", "North Korea", "Oman", "Pakistan", "Palestine",
        "Philippines", "Qatar", "Saudi Arabia", "Singapore", "South Korea",
        "Sri Lanka", "Syria", "Taiwan", "Tajikistan", "Thailand", "Timor-Leste",
        "Turkey", "Turkmenistan", "United Arab Emirates", "Uzbekistan", "Vietnam",
        "Yemen",
    ],
    "Europe": [
        "Albania", "Andorra", "Austria", "Belarus", "Belgium",
        "Bosnia and Herzegovina", "Bulgaria", "Croatia", "Cyprus", "Czechia",
        "Denmark", "England", "Estonia", "Faroe Islands", "Finland", "France",
        "Germany", "Gibraltar", "Greece", "Hungary", "Iceland", "Ireland", "Italy",
        "Kosovo", "Latvia", "Liechtenstein", "Lithuania", "Luxembourg", "Malta",
        "Moldova", "Monaco", "Montenegro", "Netherlands", "North Macedonia",
        "Northern Ireland", "Norway", "Poland", "Portugal", "Romania", "Russia",
        "San Marino", "Scotland", "Serbia", "Slovakia", "Slovenia", "Spain",
        "Sweden", "Switzerland", "Ukraine", "United Kingdom", "Vatican City",
        "Wales",
    ],
    "North America": [
        "Aruba", "Bahamas", "Barbados", "Belize", "Bermuda", "Bonaire", "Canada",
        "Cayman Islands", "Costa Rica", "Cuba", "Curaçao", "Dominica",
        "Dominican Republic", "El Salvador", "Greenland", "Grenada", "Guadeloupe",
        "Guatemala", "Haiti", "Honduras", "Jamaica", "Martinique", "Mexico",
        "Nicaragua", "Panama", "Puerto Rico", "Saint Lucia",
        "Trinidad and Tobago", "United States",
    ],
    "Oceania": [
        "Australia", "Cook Islands", "Fiji", "French Polynesia", "Guam", "Kiribati",
        "Micronesia", "New Caledonia", "New Zealand", "Palau", "Papua New Guinea",
        "Samoa", "Solomon Islands", "Tonga", "Vanuatu",
    ],
    "South America": [
        "Argentina", "Bolivia", "Brazil", "Chile", "Colombia", "Ecuador",
        "Falkland Islands", "French Guiana", "Guyana", "Paraguay", "Peru",
        "Suriname", "Uruguay", "Venezuela",
    ],
}
COUNTRY_TO_CONTINENT = {
    country: continent
    for continent, countries in CONTINENT_COUNTRIES.items()
    for country in countries
}


def normalize_tag_values(tags):
    """Fix tag values in place: literal "null" strings, unknown enum values, country aliases."""
    for field in ("season", "country", "region", "time_of_day", "mood"):
        val = tags.get(field)
        if isinstance(val, str) and val.strip().lower() in ("", "null", "none", "unknown"):
            tags[field] = None
    for field, allowed in (("season", SEASONS), ("time_of_day", TIMES_OF_DAY), ("mood", MOODS)):
        if tags.get(field) not in allowed:
            tags[field] = None
    country = tags.get("country")
    tags["country"] = COUNTRY_ALIASES.get(country, country)


def thumb_url(bing_url):
    return THUMB_RE.sub("_400x240.jpg", bing_url)


def ssl_context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()
