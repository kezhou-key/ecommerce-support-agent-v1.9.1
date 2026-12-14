"""Shared event aliases for stored embeddings, incoming queries, and lexical search."""
import re
import unicodedata

NORMALIZATION_VERSION='activity-alias-v1'

def normalize_activity_aliases(text):
    """One spelling for the same event; never merge double11 with double12."""
    text=unicodedata.normalize('NFKC',str(text))
    text=re.sub(r'双\s*(?:十二|一二|12)(?!\d)','双12',text)
    return re.sub(r'双\s*(?:十一|一一|11)(?!\d)','双11',text)
