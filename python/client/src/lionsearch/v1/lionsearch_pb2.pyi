from google.protobuf.internal import containers as _containers
from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class SearchKind(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    SEARCH_KIND_UNSPECIFIED: _ClassVar[SearchKind]
    SEARCH_KIND_WEB: _ClassVar[SearchKind]
    SEARCH_KIND_NEWS: _ClassVar[SearchKind]
SEARCH_KIND_UNSPECIFIED: SearchKind
SEARCH_KIND_WEB: SearchKind
SEARCH_KIND_NEWS: SearchKind

class SearchResult(_message.Message):
    __slots__ = ("title", "url", "snippet", "age", "page_age", "hostname", "language", "extra_snippets", "thumbnail_url", "source", "breaking")
    TITLE_FIELD_NUMBER: _ClassVar[int]
    URL_FIELD_NUMBER: _ClassVar[int]
    SNIPPET_FIELD_NUMBER: _ClassVar[int]
    AGE_FIELD_NUMBER: _ClassVar[int]
    PAGE_AGE_FIELD_NUMBER: _ClassVar[int]
    HOSTNAME_FIELD_NUMBER: _ClassVar[int]
    LANGUAGE_FIELD_NUMBER: _ClassVar[int]
    EXTRA_SNIPPETS_FIELD_NUMBER: _ClassVar[int]
    THUMBNAIL_URL_FIELD_NUMBER: _ClassVar[int]
    SOURCE_FIELD_NUMBER: _ClassVar[int]
    BREAKING_FIELD_NUMBER: _ClassVar[int]
    title: str
    url: str
    snippet: str
    age: str
    page_age: str
    hostname: str
    language: str
    extra_snippets: _containers.RepeatedScalarFieldContainer[str]
    thumbnail_url: str
    source: str
    breaking: bool
    def __init__(self, title: _Optional[str] = ..., url: _Optional[str] = ..., snippet: _Optional[str] = ..., age: _Optional[str] = ..., page_age: _Optional[str] = ..., hostname: _Optional[str] = ..., language: _Optional[str] = ..., extra_snippets: _Optional[_Iterable[str]] = ..., thumbnail_url: _Optional[str] = ..., source: _Optional[str] = ..., breaking: bool = ...) -> None: ...

class SearchResponse(_message.Message):
    __slots__ = ("kind", "query", "altered_query", "more_results_available", "results")
    KIND_FIELD_NUMBER: _ClassVar[int]
    QUERY_FIELD_NUMBER: _ClassVar[int]
    ALTERED_QUERY_FIELD_NUMBER: _ClassVar[int]
    MORE_RESULTS_AVAILABLE_FIELD_NUMBER: _ClassVar[int]
    RESULTS_FIELD_NUMBER: _ClassVar[int]
    kind: SearchKind
    query: str
    altered_query: str
    more_results_available: bool
    results: _containers.RepeatedCompositeFieldContainer[SearchResult]
    def __init__(self, kind: _Optional[_Union[SearchKind, str]] = ..., query: _Optional[str] = ..., altered_query: _Optional[str] = ..., more_results_available: bool = ..., results: _Optional[_Iterable[_Union[SearchResult, _Mapping]]] = ...) -> None: ...

class FetchResult(_message.Message):
    __slots__ = ("url", "final_url", "status", "content_type", "title", "text", "truncated", "original_length")
    URL_FIELD_NUMBER: _ClassVar[int]
    FINAL_URL_FIELD_NUMBER: _ClassVar[int]
    STATUS_FIELD_NUMBER: _ClassVar[int]
    CONTENT_TYPE_FIELD_NUMBER: _ClassVar[int]
    TITLE_FIELD_NUMBER: _ClassVar[int]
    TEXT_FIELD_NUMBER: _ClassVar[int]
    TRUNCATED_FIELD_NUMBER: _ClassVar[int]
    ORIGINAL_LENGTH_FIELD_NUMBER: _ClassVar[int]
    url: str
    final_url: str
    status: int
    content_type: str
    title: str
    text: str
    truncated: bool
    original_length: int
    def __init__(self, url: _Optional[str] = ..., final_url: _Optional[str] = ..., status: _Optional[int] = ..., content_type: _Optional[str] = ..., title: _Optional[str] = ..., text: _Optional[str] = ..., truncated: bool = ..., original_length: _Optional[int] = ...) -> None: ...

class RateLimit(_message.Message):
    __slots__ = ("limit", "remaining", "reset", "policy")
    LIMIT_FIELD_NUMBER: _ClassVar[int]
    REMAINING_FIELD_NUMBER: _ClassVar[int]
    RESET_FIELD_NUMBER: _ClassVar[int]
    POLICY_FIELD_NUMBER: _ClassVar[int]
    limit: str
    remaining: str
    reset: str
    policy: str
    def __init__(self, limit: _Optional[str] = ..., remaining: _Optional[str] = ..., reset: _Optional[str] = ..., policy: _Optional[str] = ...) -> None: ...
