"""lionsearch: a typed Brave Search client.

Responses are mapped into the ``lionsearch.v1`` protobuf messages.
"""

__version__ = "0.1.0"

from lionsearch.canonical import from_canonical_json, to_canonical_json, to_dict
from lionsearch.client import LionSearch, ResponseMeta, Result
from lionsearch.errors import ERROR_KINDS, ErrorKind, LionSearchError
from lionsearch.mapping import map_news, map_web
from lionsearch.redact import Redactor
from lionsearch.text import html_to_text
from lionsearch.v1 import lionsearch_pb2 as pb

__all__ = [
    "ERROR_KINDS",
    "ErrorKind",
    "LionSearch",
    "LionSearchError",
    "Redactor",
    "ResponseMeta",
    "Result",
    "__version__",
    "from_canonical_json",
    "html_to_text",
    "map_news",
    "map_web",
    "pb",
    "to_canonical_json",
    "to_dict",
]
