import pycountry


def country_names(codes: list[str]) -> str:
    names = []
    for code in codes[:4]:
        country = pycountry.countries.get(alpha_2=code)
        names.append(getattr(country, "common_name", country.name) if country else code)
    more = len(codes) - len(names)
    if more > 0:
        return f"{', '.join(names)} and {more} more"
    return " and ".join([", ".join(names[:-1]), names[-1]]) if len(names) > 1 else names[0]
