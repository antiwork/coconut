"""The form of the fallback models of a request (native_fallback_updates)."""

# A request holds at most this many fallback models.
MAX_MODELS = 32


def validate(models):
    if (not isinstance(models, list) or len(models) > MAX_MODELS
            or not all(isinstance(item, dict) and set(item) == {'model', 'provider'}
                       and all(isinstance(item[key], str) and item[key].strip() for key in item) for item in models)):
        raise ValueError('Select fallback models from the list.')
    return [{'model': item['model'].strip(), 'provider': item['provider'].strip()} for item in models]
