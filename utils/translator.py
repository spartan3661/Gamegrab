from .key_ring import get_api_key
import deepl

class DeepLTranslator:
    def __init__(self):
        self._cache = {}
        self._api_key = None
        self.deepl_client = None
        self._refresh_client()

    def _refresh_client(self):
        """
        Re-read the API key from the keyring so a key saved (or deleted) in
        Settings takes effect without restarting the app.
        """
        api_key = get_api_key("DeepL")
        if api_key == self._api_key:
            return
        self._api_key = api_key
        self.deepl_client = deepl.DeepLClient(api_key) if api_key else None

    def translate(self, text: str, target_lang: str = "EN-US"):
        return self.translate_many([text], target_lang=target_lang)[0]

    def translate_many(self, texts, target_lang: str = "EN-US"):
        """
        Translate a list of strings. Returns the input unchanged when no API key
        is configured. Raises deepl.DeepLException on API/network errors.
        """
        self._refresh_client()
        if not self.deepl_client:
            return list(texts)
        to_send = [t for t in texts if t and t not in self._cache]
        if to_send:
            res = self.deepl_client.translate_text(to_send, target_lang=target_lang)
            for original, returned in zip(to_send, res):
                self._cache[original] = returned.text
        return [self._cache.get(t, t) for t in texts]
