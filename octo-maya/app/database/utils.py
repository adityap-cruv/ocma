from nanoid import generate as nanoid_generate


def default_uid() -> str:
    return nanoid_generate()
