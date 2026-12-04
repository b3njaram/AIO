"""Bounded mailbox validation shared by the appliance account forms."""


def valid(value, limit=254):
    if not isinstance(value, str) or not 3 <= len(value) <= limit:
        return False
    if any(character.isspace() or ord(character) < 32 or ord(character) == 127 for character in value):
        return False
    local, at, domain = value.partition('@')
    return bool(at and local and '@' not in domain and '.' in domain and all(domain.split('.')))
