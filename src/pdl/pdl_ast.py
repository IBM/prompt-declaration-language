"""PDL programs are represented by the Pydantic data structure defined in this file."""

from collections.abc import Mapping, Sequence
from enum import StrEnum
from os import environ
from typing import (
    Annotated,
    Any,
    Callable,
    Generic,
    Literal,
    Optional,
    Type,
    TypeAlias,
    TypeVar,
    Union,
)

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Discriminator,
    Field,
    Json,
    RootModel,
    Tag,
    TypeAdapter,
)
from typing_extensions import TypeAliasType

from .pdl_context import PDLContext
from .pdl_diagnostics import Diagnostic
from .pdl_lazy import PdlLazy


def _ensure_lower(value):
    """Convert string values to lowercase for case-insensitive validation.

    Args:
        value: The value to convert (if it's a string)

    Returns:
        Lowercase string if input is a string, otherwise returns the value unchanged
    """
    if isinstance(value, str):
        return value.lower()
    return value


OptionalStr = TypeAliasType("OptionalStr", Optional[str])
"""Optional string."""
OptionalInt = TypeAliasType("OptionalInt", Optional[int])
"""Optional integer."""
OptionalFloat = TypeAliasType("OptionalFloat", Optional[float])
"""Optional floating point number."""
OptionalBool = TypeAliasType("OptionalBool", Optional[bool])
"""Optional Boolean."""
OptionalBoolOrStr = TypeAliasType("OptionalBoolOrStr", Optional[Union[bool, str]])
"""Optional boolean or string."""
OptionalAny = TypeAliasType("OptionalAny", Optional[Any])
"""Optional value of any type."""

OptionalBlockType = TypeAliasType("OptionalBlockType", Optional["BlockType"])
"""Optional block."""

ModelInput = TypeAliasType("ModelInput", Sequence[Mapping[str, Any]])
"""Type of the input of an LLM call."""
OptionalModelInput = TypeAliasType("OptionalModelInput", Optional[ModelInput])
"""Optional value of type ModelInput."""

LazyMessage = TypeAliasType("LazyMessage", PdlLazy[dict[str, Any]])
LazyMessages: TypeAlias = PDLContext


class BlockKind(StrEnum):
    FUNCTION = "function"
    CALL = "call"
    MODEL = "model"
    CODE = "code"
    GET = "get"
    DATA = "data"
    SEQUENCE = "sequence"
    TEXT = "text"
    LASTOF = "lastOf"
    ARRAY = "array"
    OBJECT = "object"
    MESSAGE = "message"
    IF = "if"
    MATCH = "match"
    REPEAT = "repeat"
    MAP = "map"
    READ = "read"
    INCLUDE = "include"
    IMPORT = "import"
    FACTOR = "factor"
    AGGREGATOR = "aggregator"
    EMPTY = "empty"
    ERROR = "error"


class PdlLocationType(BaseModel):
    """Internal data structure to keep track of the source location information.

    `path` is the block path inside the file, e.g. `["text", "[2]", "model"]`.
    `line` and `col` are 1-based positions of that block in `file`, taken from
    the YAML parser's own marks; `0` means unknown.

    The per-file line data that used to sit here as `table` now lives in
    `pdl_location_utils.SOURCES`, keyed by `file`. A location that carried its
    file's line table could be -- and was -- built with one file's `path` and
    another file's table; see DROP #6 in `docs/error-reporting/INVENTORY.md`.
    """

    model_config = ConfigDict(extra="forbid")
    path: list[str]
    file: str
    line: int = 0
    col: int = 0


OptionalPdlLocationType = TypeAliasType(
    "OptionalPdlLocationType", PdlLocationType | None
)
"""Optional location type."""


# Value for blocks without source location information
empty_block_location = PdlLocationType(file="", path=[], line=0, col=0)


LocalizedExpressionT = TypeVar("LocalizedExpressionT")
"""Type variable for the result type of a localized expression."""


class LocalizedExpression(BaseModel, Generic[LocalizedExpressionT]):
    """Internal data structure for expressions with location information."""

    model_config = ConfigDict(
        extra="forbid",
        use_attribute_docstrings=True,
        arbitrary_types_allowed=True,
        model_title_generator=(lambda _: "LocalizedExpression"),
    )
    pdl__expr: Any
    pdl__result: LocalizedExpressionT | None = None
    pdl__location: OptionalPdlLocationType = None


ExpressionTypeT = TypeVar("ExpressionTypeT")
"""Type variable for the result type of an expression."""
ExpressionType: TypeAlias = LocalizedExpression[ExpressionTypeT] | ExpressionTypeT | str
"""Expressions are represented Jinja as strings in between `${` and `}`."""

ExpressionStr = TypeAliasType("ExpressionStr", ExpressionType[str])
"""Expression evaluating into a string."""

OptionalExpressionStr = TypeAliasType("OptionalExpressionStr", ExpressionStr | None)
"""Optional expression evaluating into a string."""

ExpressionInt = TypeAliasType("ExpressionInt", ExpressionType[int])
"""Expression evaluating into an int."""

OptionalExpressionInt = TypeAliasType("OptionalExpressionInt", ExpressionInt | None)
"""Optional expression evaluating into an int."""

ExpressionFloat = TypeAliasType("ExpressionFloat", ExpressionType[float])
"""Expression evaluating into an float."""

OptionalExpressionFloat = TypeAliasType(
    "OptionalExpressionFloat", ExpressionFloat | None
)
"""Optional expression evaluating into an float."""

ExpressionFloatOrFloatFloat = TypeAliasType(
    "ExpressionFloatOrFloatFloat", ExpressionType[float | tuple[float, float]]
)
"""Expression evaluating into a pair of floats."""

ExpressionBool = TypeAliasType("ExpressionBool", ExpressionType[bool])
"""Expression evaluating into a bool."""

OptionalExpressionBool = TypeAliasType("OptionalExpressionBool", ExpressionBool | None)
"""Optional expression evaluating into a bool."""

ExpressionList = TypeAliasType("ExpressionList", ExpressionType[list])
"""Expression evaluating into a list."""

OptionalExpressionList = TypeAliasType("OptionalExpressionList", ExpressionList | None)
"""Optional expression evaluating into a list."""

ExpressionDictStr = TypeAliasType("ExpressionDictStr", ExpressionType[dict[str, Any]])
""""Expression evaluating into a dict[str, Any]."""

OptionalExpressionDictStr = TypeAliasType(
    "OptionalExpressionDictStr", ExpressionDictStr | None
)
"""Optional expression evaluating into a dict[str, Any]."""


class Pattern(BaseModel):
    """Common fields for structured patterns."""

    model_config = ConfigDict(extra="forbid")
    def_: OptionalStr = Field(default=None, alias="def")
    """Name of the variable used to store the value matched by the pattern.
    """


class OrPattern(Pattern):
    """Match any of the patterns."""

    anyOf: list["PatternType"]
    """List of possible patterns."""


class ArrayPattern(Pattern):
    """Match an array."""

    array: list["PatternType"]
    """Shape of the array to match."""


class ObjectPattern(Pattern):
    """Match an object."""

    object: dict[str, "PatternType"]
    """Shape of the object to match."""


class AnyPattern(Pattern):
    """Match any value."""

    any: Literal[None]
    """Matches any value (set to None to indicate wildcard matching)."""


PatternType = TypeAliasType(
    "PatternType",
    None
    | bool
    | int
    | float
    | str
    | OrPattern
    | ArrayPattern
    | ObjectPattern
    | AnyPattern,
)
"""Patterns allowed to match values in a `case` clause."""


BasePdlType: TypeAlias = Literal[
    "null",
    "boolean",
    "string",
    "number",
    "integer",
    "array",
    "object",
    # deprecated syntax below
    "bool",
    "str",
    "float",
    "int",
    "list",
    "obj",
]
"""Base types."""


class PdlType(BaseModel):
    """Common fields for PDL types."""

    model_config = ConfigDict(extra="forbid")


class OptionalPdlType(PdlType):
    """Optional type."""

    optional: "PdlTypeType"
    """The wrapped type that is optional."""


class JsonSchemaTypePdlType(PdlType):
    """Json Schema with a type field."""

    model_config = ConfigDict(extra="allow")

    type: str | list[str]
    """Data type that a schema should expect."""


class EnumPdlType(PdlType):
    """Json Schema with an `enum` field."""

    model_config = ConfigDict(extra="allow")

    enum: list[Any]
    """List of allowed values in the type."""


class ObjectPdlType(PdlType):
    """Object type."""

    object: dict[str, "PdlTypeType"]
    """Fields of the objects with their types."""


PdlTypeType = TypeAliasType(
    "PdlTypeType",
    Annotated[
        "Union[None,"  # pyright: ignore
        "      BasePdlType,"
        "      EnumPdlType,"
        "      list['PdlTypeType'],"
        "      OptionalPdlType,"
        "      JsonSchemaTypePdlType,"
        "      ObjectPdlType,"
        "      dict[str, 'PdlTypeType']]",
        Field(union_mode="left_to_right"),
    ],
)
"""Types."""

# TypeAdapter for validating and parsing PDL type specifications
pdl_type_adapter = TypeAdapter(PdlTypeType)  # pyright: ignore[reportArgumentType]


class Parser(BaseModel):
    """Common fields for all parsers (`parser` field)."""

    model_config = ConfigDict(extra="forbid")
    description: OptionalStr = None
    """Documentation associated to the parser.
    """
    spec: PdlTypeType = None
    """Expected type of the parsed value.
    """


class PdlParser(Parser):
    """Use a PDL program as a parser specification (experimental)."""

    pdl: "BlockType"
    """PDL program describing the shape of the expected value."""


class RegexParser(Parser):
    """A regular expression parser."""

    regex: str
    """Regular expression to parse the value."""
    mode: Annotated[
        Literal["search", "match", "fullmatch", "split", "findall"],
        BeforeValidator(_ensure_lower),
    ] = "fullmatch"
    """Function used to parse to value (https://docs.python.org/3/library/re.html)."""


ParserType = TypeAliasType(
    "ParserType", Union[Literal["json", "jsonl", "yaml", "csv"], PdlParser, RegexParser]
)
"""Different parsers."""
OptionalParserType = TypeAliasType("OptionalParserType", Optional[ParserType])
"""Optional parser."""

RoleType: TypeAlias = OptionalStr
"""Role name."""


class ContributeTarget(StrEnum):
    """Values allowed in the `contribute` field."""

    RESULT = "result"
    CONTEXT = "context"
    STDOUT = "stdout"
    STDERR = "stderr"


class ContributeValue(BaseModel):
    """Contribution of a specific value instead of the default one."""

    model_config = ConfigDict(extra="forbid")

    value: ExpressionType[Any]
    """Value to contribute."""


ContributeElement = TypeAliasType(
    "ContributeElement", Union[ContributeTarget, str, dict[str, ContributeValue]]
)
"""Type of the contribute field."""


class RetryConfiguration(BaseModel):
    """Configuration of the `retry` field."""

    model_config = ConfigDict(extra="forbid", use_attribute_docstrings=True)

    tries: ExpressionInt = -1
    """The maximum number of retries, in addition to the initial execution of the
    block. default: -1 (infinite).
    """

    exceptions: ExpressionType[str | Type[Exception] | list[str | Type[Exception]]] = (
        "Exception"
    )
    """An exception or a list of exceptions to catch.
    Exceptions can be given either as Python exception classes or as their names.
    Any other exception is raised without retrying the block.
    """

    delay: ExpressionFloat = 0.0
    """Number of seconds to wait before the first retry.
    """

    max_delay: OptionalExpressionFloat = None
    """The maximum value of delay, applied before the jitter is added. default: None (no limit).
    """

    backoff: ExpressionFloat = 1.0
    """Multiplier applied to delay between attempts.
    """

    jitter: ExpressionFloatOrFloatFloat = 0.0
    """Extra seconds added to delay between attempts, fixed if a number, random if a range tuple (min, max).
    """


class ExpectationType(BaseModel):
    """Single expectation definition."""

    model_config = ConfigDict(extra="forbid")

    expect: ExpressionType[Any]
    """English description of the expectation"""

    feedback: ExpressionType["FunctionBlock"] | None = None
    """Feedback function for the expectation"""


ExpectationsType = TypeAliasType("ExpectationsType", Sequence[ExpectationType])
"""Type of expectations field"""


class PdlTiming(BaseModel):
    """Internal data structure to record timing information in the trace."""

    model_config = ConfigDict(extra="forbid")
    start_nanos: OptionalInt = 0
    """Time at which block execution began.
    """
    end_nanos: OptionalInt = 0
    """Time at which block execution ended.
    """
    first_use_nanos: OptionalInt = 0
    """Time at which the value of the block was needed for the first time.
    """
    timezone: OptionalStr = ""
    """Timezone of start_nanos and end_nanos.
    """


OptionalPdlTiming = TypeAliasType("OptionalPdlTiming", Optional[PdlTiming])
"""Optional execution time information."""


class PdlUsage(BaseModel):
    """Internal data structure to record token consumption usage information."""

    model_calls: int = 0
    """Number of calls to LLMs.
    """
    completion_tokens: int = 0
    """Completion tokens consumed.
    """
    prompt_tokens: int = 0
    """Prompt tokens consumed.
    """


OptionalPdlUsage = TypeAliasType("OptionalPdlUsage", Optional[PdlUsage])
"""Optional usage of statistics of an LLM call."""


class Block(BaseModel):
    """Common fields for all PDL blocks."""

    model_config = ConfigDict(
        extra="forbid",
        use_attribute_docstrings=True,
        arbitrary_types_allowed=True,
        validate_by_name=True,
    )

    description: OptionalStr = None
    """Documentation associated to the block.
    """
    spec: PdlTypeType = None
    """Type specification of the result of the block.
    """
    defs: dict[str, "BlockType"] = Field(
        default_factory=dict, json_schema_extra={"default": {}}
    )
    """Set of definitions executed before the execution of the block.
    """
    def_: OptionalStr = Field(default=None, alias="def")
    """Name of the variable used to store the result of the execution of the block.
    """
    contribute: Sequence[ContributeElement] = Field(
        default_factory=lambda: [ContributeTarget.RESULT, ContributeTarget.CONTEXT],
        json_schema_extra={
            "default": [ContributeTarget.RESULT, ContributeTarget.CONTEXT]
        },
    )
    """Indicate if the block contributes to the result and background context.
    """
    parser: Annotated[OptionalParserType, BeforeValidator(_ensure_lower)] = None
    """Parser to use to construct a value out of a string result."""
    fallback: OptionalBlockType = None
    """Block to execute in case of error.
    """
    retry: OptionalInt | RetryConfiguration = None
    """The maximum number of times to retry when an error occurs within a block.
    """
    trace_error_on_retry: OptionalBoolOrStr = None
    """Whether to add the errors while retrying to the trace. Set this to true to use retry feature for multiple LLM trials.
    """

    expectations: ExpectationsType = Field(
        default_factory=list, json_schema_extra={"default": []}
    )
    """Specify any expectations that the result of the block must satisfy.
    """
    role: RoleType = None
    """Role associated to the block and sub-blocks.
    Typical roles are `system`, `user`, and `assistant`,
    but there may be other roles such as `available_tools`.
    """
    # Fields for internal use
    pdl__context: OptionalModelInput = Field(
        default_factory=list, json_schema_extra={"default": []}
    )
    """Current context."""
    pdl__id: OptionalStr = ""
    """Unique identifier for this block."""
    pdl__result: OptionalAny = None
    """Result of the execution of the block."""
    pdl__location: OptionalPdlLocationType = None
    pdl__timing: OptionalPdlTiming = None
    """Execution timing information."""


class LeafBlock(Block):
    """Base class for blocks that directly contribute their value to the context."""

    # Field for internal use
    pdl__is_leaf: Literal[True] = True


class IndependentEnum(StrEnum):
    """Enumeration for context execution mode in structured blocks.

    - INDEPENDENT: Execute with fresh context (parallel execution)
    - DEPENDENT: Execute with accumulated context (sequential execution)
    """

    INDEPENDENT = "independent"
    DEPENDENT = "dependent"


class StructuredBlock(Block):
    """Base class for blocks that do not directly contribute to the context but contain sub-blocks that can contribute."""

    # Field for internal use
    pdl__is_leaf: Literal[False] = False
    context: IndependentEnum = IndependentEnum.DEPENDENT


class FunctionBlock(LeafBlock):
    """Function declaration."""

    kind: Literal[BlockKind.FUNCTION] = BlockKind.FUNCTION
    function: dict[str, PdlTypeType] | None
    """Functions parameters with their types.
    """
    return_: "BlockType" = Field(..., alias="return")
    """Body of the function.
    """
    signature: Json | None = None
    """Function signature computed from the function definition.
    """


class CallBlock(LeafBlock):
    """Calling a function."""

    kind: Literal[BlockKind.CALL] = BlockKind.CALL
    call: ExpressionType[FunctionBlock]
    """Function to call.
    """
    args: ExpressionType[Any] = {}
    """Arguments of the function with their values.
    """
    # Field for internal use
    pdl__trace: OptionalBlockType = None


class LitellmParameters(BaseModel):
    """Parameters passed to LiteLLM. More details at [https://docs.litellm.ai/docs/completion/input](https://docs.litellm.ai/docs/completion/input).

    Note that not all models and platforms accept all parameters.
    """

    model_config = ConfigDict(extra="allow", protected_namespaces=())
    timeout: float | str | None = None
    """Timeout in seconds for completion requests (Defaults to 600 seconds).
    """
    temperature: float | str | None = None
    """The temperature parameter for controlling the randomness of the output (default is 1.0).
    """
    top_p: float | str | None = None
    """The top-p parameter for nucleus sampling (default is 1.0).
    """
    n: int | str | None = None
    """The number of completions to generate (default is 1).
    """
    # stream: Optional[bool] = None
    # """If True, return a streaming response (default is False).
    # """
    # stream_options: Optional[dict] = None
    # """A dictionary containing options for the streaming response. Only set this when you set stream: true.
    # """
    stop: str | list[str] | None = None
    """Up to 4 sequences where the LLM API will stop generating further tokens.
    """
    max_tokens: int | str | None = None
    """The maximum number of tokens in the generated completion (default is infinity).
    """
    presence_penalty: float | str | None = None
    """It is used to penalize new tokens based on their existence in the text so far.
    """
    frequency_penalty: float | str | None = None
    """It is used to penalize new tokens based on their frequency in the text so far.
    """
    logit_bias: dict | str | None = None
    """Used to modify the probability of specific tokens appearing in the completion.
    """
    user: str | None = None
    """A unique identifier representing your end-user. This can help the LLM provider to monitor and detect abuse.
    """
    # openai v1.0+ new params
    response_format: dict | str | None = None
    seed: int | str | None = None
    tools: list | str | None = None
    tool_choice: str | dict | None = None
    logprobs: bool | str | None = None
    """Whether to return log probabilities of the output tokens or not. If true, returns the log probabilities of each output token returned in the content of message
    """
    top_logprobs: int | str | None = None
    """top_logprobs (int, optional): An integer between 0 and 5 specifying the number of most likely tokens to return at each token position, each with an associated log probability. logprobs must be set to true if this parameter is used.
    """
    parallel_tool_calls: bool | str | None = None
    """Whether to enable parallel execution of tool calls."""
    # deployment_id = None
    extra_headers: dict | str | None = None
    """Additional headers to include in the request.
    """
    # soon to be deprecated params by OpenAI
    functions: list | str | None = None
    """A list of functions to apply to the conversation messages (default is an empty list)
    """
    function_call: str | None = None
    """The name of the function to call within the conversation (default is an empty string)
    """
    # set api_base, api_version, api_key
    base_url: str | None = environ.get("OPENAI_BASE_URL")
    """Base URL for the API (default is None).
    """
    api_version: str | None = None
    """API version (default is None).
    """
    api_key: str | None = None
    """API key (default is None).
    """
    model_list: list | str | None = None  # pass in a list of api_base,keys, etc.
    """List of api base, version, keys.
    """
    # Optional liteLLM function params
    mock_response: str | None = None
    """If provided, return a mock completion response for testing or debugging purposes (default is None).
    """
    custom_llm_provider: str | None = None
    """Used for Non-OpenAI LLMs, Example usage for bedrock, set model="amazon.titan-tg1-large" and custom_llm_provider="bedrock"
    """
    max_retries: int | str | None = None
    """The number of retries to attempt (default is 0).
    """


class OpenaiParameters(BaseModel):
    """Parameters for OpenAI API calls."""

    model_config = ConfigDict(extra="allow", protected_namespaces=())

    # Client configuration (subfields within parameters)
    api_key: str | None = None
    """OpenAI API key (default is None, uses OPENAI_API_KEY environment variable).
    """
    base_url: str | None = None
    """Base URL for the OpenAI API (default is None, uses https://api.openai.com/v1).
    """
    organization: str | None = None
    """OpenAI organization ID (default is None).
    """


class ModelPlatform(StrEnum):
    LITELLM = "litellm"
    GRANITEIO = "granite-io"
    OPENAI = "openai"


class ModelBlock(LeafBlock):
    """Common fields for the `model` blocks."""

    kind: Literal[BlockKind.MODEL] = BlockKind.MODEL
    input: "BlockType" = "${ pdl_context }"
    """Messages to send to the model.
    """
    modelResponse: OptionalStr = None
    """Variable where to store the raw response of the model.
    """
    # Field for internal use
    pdl__trace: OptionalBlockType = None
    pdl__usage: OptionalPdlUsage = None
    """Tokens consumed during model call
    """
    pdl__model_input: OptionalModelInput = None


class LitellmModelBlock(ModelBlock):
    """
    Call an LLM through [the LiteLLM API](https://docs.litellm.ai/).

    Example:
    ```PDL
    model: ollama/granite-code:8b
    parameters:
      stop: ['!']
    ```
    """

    platform: Literal[ModelPlatform.LITELLM] = ModelPlatform.LITELLM
    """Optional field to ensure that the block is using LiteLLM.
    """
    model: ExpressionStr
    """Name of the model following the LiteLLM convention.
    """
    parameters: LitellmParameters | ExpressionType[dict] | None = None
    """Parameters to send to the model.
    """
    structuredDecoding: OptionalBool = True
    """Perform structured decoding if possible (i.e., `parser` and `spec` are provided and the inference platform supports it)."""


class GraniteioProcessor(BaseModel):
    type: OptionalExpressionStr = None
    """Type of IO processor.
    """
    model: OptionalExpressionStr = None
    """Model name used by the backend.
    """
    backend: ExpressionType[str | dict[str, Any] | object]
    """Backend object or name and configuration.
    """


class GraniteioModelBlock(ModelBlock):
    """Call an LLM through the granite-io API."""

    platform: Literal[ModelPlatform.GRANITEIO] = ModelPlatform.GRANITEIO
    """Optional field to ensure that the block is using granite-io.
    """
    processor: GraniteioProcessor | ExpressionType[object]
    """IO Processor configuration or object.
    """
    parameters: ExpressionType[dict[str, Any]] | None = None
    """Parameters sent to the model.
    """


class OpenaiModelBlock(ModelBlock):
    """
    Call an LLM through the OpenAI API.

    Example:
    ```PDL
    model: gpt-4
    platform: openai
    parameters:
      temperature: 0.7
      max_tokens: 100
    ```
    """

    platform: Literal[ModelPlatform.OPENAI] = ModelPlatform.OPENAI
    """Optional field to ensure that the block is using OpenAI.
    """
    model: ExpressionStr
    """Name of the OpenAI model to use (e.g., 'gpt-4', 'gpt-3.5-turbo').
    """
    parameters: OpenaiParameters | ExpressionType[dict] | None = None
    """Parameters to send to the OpenAI API.
    """
    structuredDecoding: OptionalBool = True
    """Perform structured decoding if possible (i.e., `parser` and `spec` are provided)."""


class BaseCodeBlock(LeafBlock):
    """Base class for code execution blocks."""

    kind: Literal[BlockKind.CODE] = BlockKind.CODE


class CodeBlock(BaseCodeBlock):
    """Common fields for the `code` blocks."""

    code: "BlockType"
    """Code to execute.
    """
    scope: OptionalExpressionDictStr = None
    """Scope to use for the code execution. If not provided, the global scope is used.
    """


class PythonCodeBlock(CodeBlock):
    """
    Execute Python code.

    Example:
    ```PDL
    lang: python
    code: |
        import random
        # (In PDL, set `result` to the output you wish for your code block.)
        result = random.randint(1, 20)
    ```
    """

    lang: Annotated[Literal["python"], BeforeValidator(_ensure_lower)] = "python"
    """Programming language of the code.
    """


class IPythonCodeBlock(CodeBlock):
    """
    Execute Python code as in iPython cell.

    Example:
    ```PDL
    lang: python
    code: |
        import random
        random.randint(1, 20)
    ```
    """

    lang: Annotated[Literal["ipython"], BeforeValidator(_ensure_lower)] = "ipython"
    """Programming language of the code.
    """


class JinjaCodeBlock(CodeBlock):
    """
    Execute Jinja code.

    Example:
    ```PDL
    defs:
      name: John
    lang: jinja
    code: |
      Hello {{ name }}!
    ```
    """

    lang: Annotated[Literal["jinja"], BeforeValidator(_ensure_lower)] = "jinja"
    """Programming language of the code.
    """

    parameters: OptionalExpressionDictStr = None
    """Parameters to pass to the Jinja template.
    """


class PdlCodeBlock(CodeBlock):
    """
    Execute PDL code.

    Example:
    ```PDL
    defs:
      x:
        data: ${ y }
        raw: true
      y: World
    lang: pdl
    code: |
      Hello ${ x }!
    ```
    """

    lang: Annotated[Literal["pdl"], BeforeValidator(_ensure_lower)] = "pdl"
    """Programming language of the code.
    """


class CommandCodeBlock(CodeBlock):
    """
    Execute shell command.

    Example:
    ```PDL
    lang: command
    code: |
        ls -l
    ```
    """

    lang: Annotated[Literal["command"], BeforeValidator(_ensure_lower)] = "command"
    """Programming language of the code.
    """


class ArgsBlock(BaseCodeBlock):
    """
    Execute a command line, which will spawn a subprocess with the given argument vector. Note: if you need a shell script execution, you must wrap your command line in /bin/sh or some shell of your choosing.

    Example:
    ```PDL
    args:
    - /bin/sh
    - "-c"
    - "if [[ $x = 1 ]]; then echo y; else echo n; fi"
    ```
    """

    lang: Annotated[Literal["command"], BeforeValidator(_ensure_lower)] = "command"
    args: list[ExpressionStr]
    """The argument vector to spawn.
    """


class GetBlock(LeafBlock):
    """
    Get the value of a variable.

    The GetBlock is deprecated.  Use DataBlock instead.
    """

    kind: Literal[BlockKind.GET] = BlockKind.GET
    get: str
    """Name of the variable to access."""


class DataBlock(LeafBlock):
    """
    Arbitrary value, equivalent to JSON.

    Example. As part of a `defs` section, set `numbers` to the list `[1, 2, 3, 4]`:
    ```PDL
    defs:
      numbers:
        data: [1, 2, 3, 4]
    ```

    Example.  Evaluate `${ TEST.answer }` in
    [Jinja](https://jinja.palletsprojects.com/en/stable/), passing
    the result to a regex parser with capture groups.  Set
    `EXTRACTED_GROUND_TRUTH` to an object with attribute `answer`,
    a string, containing the value of the capture group.
    ```PDL
    - data: ${ TEST.answer }
      parser:
        regex: "(.|\\n)*#### (?P<answer>([0-9])*)\\n*"
        spec:
          answer: string
      def: EXTRACTED_GROUND_TRUTH
    ```
    """

    kind: Literal[BlockKind.DATA] = BlockKind.DATA
    data: ExpressionType[Any]
    """Value defined."""
    raw: bool = False
    """Do not evaluate expressions inside strings."""


class MessageBlock(LeafBlock):
    """Create a message."""

    kind: Literal[BlockKind.MESSAGE] = BlockKind.MESSAGE
    content: "BlockType"
    """Content of the message."""
    name: OptionalExpressionStr = None
    """For example, the name of the tool that was invoked, for which this message is the tool response."""
    tool_call_id: OptionalExpressionStr = None
    """The id of the tool invocation for which this message is the tool response."""
    tool_calls: OptionalExpressionList = None
    """List of tool invocations made by the assistant in this message."""


class ReadBlock(LeafBlock):
    """Read from a file or standard input.

    Example. Read from the standard input with a prompt starting with `> `.
    ```PDL
    read:
    message: "> "
    ```

    Example. Read the file `./data.yaml` in the same directory of the PDL file containing the block and parse it into YAML.
    ```PDL
    read: ./data.yaml
    parser: yaml
    ```
    """

    kind: Literal[BlockKind.READ] = BlockKind.READ
    read: OptionalExpressionStr
    """Name of the file to read. If `None`, read the standard input.
    """
    message: OptionalStr = None
    """Message to prompt the user to enter a value.
    """
    multiline: bool = False
    """Indicate if one or multiple lines should be read.
    """


class FactorBlock(LeafBlock):
    """Condition the model."""

    kind: Literal[BlockKind.FACTOR] = BlockKind.FACTOR
    factor: ExpressionType[float]
    """Score to condition the model.
    """
    resample: bool = True
    """Allow to raise the Resampling exception during the execution of the block.
    """
    # Field for internal use
    pdl__score: OptionalFloat = None


class AggregatorConfig(BaseModel):
    """Common fields for all aggregator configurations."""

    model_config = ConfigDict(
        extra="forbid",
        use_attribute_docstrings=True,
        arbitrary_types_allowed=True,
    )

    description: str | None = None
    """Documentation associated to the aggregator config.
    """


class FileAggregatorConfig(AggregatorConfig):
    file: ExpressionType[str]
    """Name of the file to which contribute."""
    mode: ExpressionType[str] = "w"
    """File opening mode."""
    encoding: ExpressionType[str | None] = "utf-8"
    """File encoding."""
    prefix: ExpressionType[str] = ""
    """Prefix to the contributed value."""
    suffix: ExpressionType[str] = "\n"
    """Suffix to the contributed value."""
    flush: ExpressionType[bool] = False
    """Whether to forcibly flush the stream."""


AggregatorType: TypeAlias = Literal["context"] | FileAggregatorConfig


class AggregatorBlock(LeafBlock):
    """Create a new aggregator that can be use in the `contribute` field."""

    kind: Literal[BlockKind.AGGREGATOR] = BlockKind.AGGREGATOR
    aggregator: AggregatorType
    """Configuration for the aggregator (context or file-based)."""


class ErrorBlock(LeafBlock):
    """Block representing an error generated at runtime."""

    kind: Literal[BlockKind.ERROR] = BlockKind.ERROR
    msg: str
    """Error message.
    """
    program: "BlockType"
    """Block that raised the error.
    """


class EmptyBlock(LeafBlock):
    """Block without an action. It can contain definitions."""

    kind: Literal[BlockKind.EMPTY] = BlockKind.EMPTY


class JoinConfig(BaseModel):
    """Configure how loop iterations or sequence of blocks should be combined."""

    model_config = ConfigDict(
        extra="forbid", use_attribute_docstrings=True, validate_by_name=True
    )


class JoinText(JoinConfig):
    """Join loop iterations or sequence of blocks as a string."""

    as_: Literal["text"] = Field(alias="as", default="text")
    """String concatenation of the result of each iteration.
    """

    with_: str = Field(alias="with", default="")
    """String used to concatenate each iteration of the loop.
    """


class JoinArray(JoinConfig):
    """Join loop iterations or sequence of blocks as an array."""

    as_: Literal["array"] = Field(alias="as")
    """Return the result of each iteration as an array.
    """


class JoinObject(JoinConfig):
    """Join loop iterations or sequence of blocks as an object."""

    as_: Literal["object"] = Field(alias="as")
    """Return the union of the objects created at each iteration.
    """


class JoinLastOf(JoinConfig):
    """Join loop iterations or sequence of blocks as the value of the last iteration."""

    as_: Literal["lastOf"] = Field(alias="as")
    """Return the result of the last iteration.
    """


class JoinReduce(JoinConfig):
    """Join loop iterations or sequence of blocks as the value of the last iteration."""

    as_: Literal["reduce"] = Field(alias="as", default="reduce")

    reduce: ExpressionType[Callable]
    """Function used to combine the results."""


JoinType = TypeAliasType(
    "JoinType", Union[JoinText, JoinArray, JoinObject, JoinLastOf, JoinReduce]
)
"""Different ways to join loop iterations or sequence of blocks."""


class SequenceBlock(StructuredBlock):
    """Generalization of the `text`, `lastOf`, `array`, and `object` blocks combining a list of blocks with a `join` operator."""

    kind: Literal[BlockKind.SEQUENCE] = BlockKind.SEQUENCE
    sequence: list["BlockType"]
    """Sequence of blocks to join."""
    join: JoinType
    """Define how to combine the result of each block.
    """


class TextBlock(StructuredBlock):
    """Create the concatenation of the stringify version of the result of each block of the list of blocks."""

    kind: Literal[BlockKind.TEXT] = BlockKind.TEXT
    text: "BlockOrBlocksType"
    """Body of the text.
    """


class LastOfBlock(StructuredBlock):
    """Return the value of the last block if the list of blocks."""

    kind: Literal[BlockKind.LASTOF] = BlockKind.LASTOF
    lastOf: list["BlockType"]
    """Sequence of blocks to execute."""


class ArrayBlock(StructuredBlock):
    """Return the array of values computed by each block of the list of blocks."""

    kind: Literal[BlockKind.ARRAY] = BlockKind.ARRAY
    array: list["BlockType"]
    """Elements of the array."""


class ObjectBlock(StructuredBlock):
    """Return the object where the value of each field is defined by a block. If the body of the object is an array, the resulting object is the union of the objects computed by each element of the array."""

    kind: Literal[BlockKind.OBJECT] = BlockKind.OBJECT
    object: dict[str, "BlockType"] | list["BlockType"]
    """Object fields with their block definitions, or a list of blocks that produce objects to merge."""


class IfBlock(StructuredBlock):
    """
    Conditional control structure.

    Example:
    ```PDL
    defs:
      answer:
        read:
        message: "Enter a number? "
    if: ${ (answer | int) == 42 }
    then: You won!
    ```
    """

    kind: Literal[BlockKind.IF] = BlockKind.IF
    condition: ExpressionBool = Field(alias="if")
    """Condition.
    """
    then: "BlockType"
    """Branch to execute if the condition is true.
    """
    else_: OptionalBlockType = Field(default=None, alias="else")
    """Branch to execute if the condition is false.
    """


class MatchCase(BaseModel):
    """Case of a match."""

    model_config = ConfigDict(extra="forbid")
    case: PatternType | None = None
    """Value to match.
    """
    if_: OptionalExpressionBool = Field(default=None, alias="if")
    """Boolean condition to satisfy.
    """
    then: "BlockType"
    """Branch to execute if the value is matched and the condition is satisfied.
    """
    # Field for internal use
    pdl__case_result: OptionalBool = None
    pdl__if_result: OptionalBool = None
    pdl__matched: OptionalBool = None


class MatchBlock(StructuredBlock):
    """Match control structure.

    Example:
    ```PDL
    defs:
      answer:
        read:
        message: "Enter a number? "
    match: ${ (answer | int) }
    with:
    - case: 42
      then: You won!
    - case:
        any:
        def: x
      if: ${ x > 42 }
      then: Too high
    - then: Too low
    """

    kind: Literal[BlockKind.MATCH] = BlockKind.MATCH
    match_: ExpressionType[Any] = Field(alias="match")
    """Matched expression.
    """
    with_: list[MatchCase] = Field(alias="with")
    """List of cases to match.
    """


class RepeatBlock(StructuredBlock):
    """
    Repeat the execution of a block sequentially.
    The scope and `pdl_context` are accumulated in between iterations.

    For loop example:
    ```PDL
    for:
        number: [1, 2, 3, 4]
        name: ["Bob", "Carol", "David", "Ernest"]
    repeat:
        "${ name }'s number is ${ number }\\n"
    ```

    While loop:
    ```PDL
    defs:
      i: 0
    while: ${i < 5}
    repeat:
        defs:
          i: ${ i + 1}
        data: ${ i }
    join:
      as: array
    ```
    """

    kind: Literal[BlockKind.REPEAT] = BlockKind.REPEAT
    for_: dict[str, ExpressionType[list]] | None = Field(default=None, alias="for")
    """Arrays to iterate over.
    """
    index: OptionalStr = None
    """Name of the variable containing the loop iteration.
    """
    while_: ExpressionBool = Field(default=True, alias="while")
    """Condition to stay at the beginning of the loop.
    """
    repeat: "BlockType"
    """Body of the loop.
    """
    until: ExpressionBool = False
    """Condition to exit at the end of the loop.
    """
    maxIterations: OptionalExpressionInt = None
    """Maximal number of iterations to perform.
    """
    join: JoinType = JoinText()
    """Define how to combine the result of each iteration.
    """
    # Field for internal use
    pdl__trace: list["BlockType"] | None = None


class MapBlock(StructuredBlock):
    """
    Independent executions of  a block.
    Repeat the execution of a block starting from the initial scope
    and `pdl_context`.

    For loop example:
    ```PDL
    for:
        number: [1, 2, 3, 4]
        name: ["Bob", "Carol", "David", "Ernest"]
    map:
        "${ name }'s number is ${ number }\\n"
    ```

    Bounded loop:
    ```PDL
    index: i
    maxIterations: 5
    map:
        ${ i }
    join:
      as: array
    ```
    """

    kind: Literal[BlockKind.MAP] = BlockKind.MAP
    for_: dict[str, ExpressionType[list]] | None = Field(default=None, alias="for")
    """Arrays to iterate over.
    """
    index: OptionalStr = None
    """Name of the variable containing the loop iteration.
    """
    map: "BlockType"
    """Body of the iterator.
    """
    maxIterations: OptionalExpressionInt = None
    """Maximal number of iterations to perform.
    """
    join: JoinType = JoinText()
    """Define how to combine the result of each iteration.
    """
    maxWorkers: OptionalInt = None
    """Maximal number of workers to execute the map in parallel. Is it is set to `0`, the execution is sequential otherwise it is given as argument to the `ThreadPoolExecutor`.
    """
    # Field for internal use
    pdl__trace: list["BlockType"] | None = None


class IncludeBlock(StructuredBlock):
    """Include a PDL file."""

    kind: Literal[BlockKind.INCLUDE] = BlockKind.INCLUDE
    include: str
    """Name of the file to include.
    """
    # Field for internal use
    pdl__trace: OptionalBlockType = None


class ImportBlock(StructuredBlock):
    """Import a PDL file."""

    kind: Literal[BlockKind.IMPORT] = BlockKind.IMPORT
    import_: str = Field(alias="import")
    """Name of the file to import.
    """
    # Field for internal use
    pdl__trace: OptionalBlockType = None


ExpressionBlock = TypeAliasType("ExpressionBlock", Union[None, bool, int, float, str])
"""Expression as blocks"""
LeafBlockType: TypeAlias = (
    FunctionBlock
    | CallBlock
    | LitellmModelBlock
    | GraniteioModelBlock
    | OpenaiModelBlock
    | PythonCodeBlock
    | IPythonCodeBlock
    | JinjaCodeBlock
    | PdlCodeBlock
    | CommandCodeBlock
    | ArgsBlock
    | GetBlock
    | DataBlock
    | MessageBlock
    | ReadBlock
    | FactorBlock
    | AggregatorBlock
    | ErrorBlock
    | EmptyBlock
)
"""Blocks that directly contribute their value to the context.
"""
StructuredBlockType: TypeAlias = (
    SequenceBlock
    | TextBlock
    | LastOfBlock
    | ArrayBlock
    | ObjectBlock
    | IfBlock
    | MatchBlock
    | RepeatBlock
    | MapBlock
    | IncludeBlock
    | ImportBlock
)
"""Blocks that contain sub-blocks that can contribute to the context.
"""
AdvancedBlockType: TypeAlias = LeafBlockType | StructuredBlockType
"""Different types of blocks with all their fields.
"""


EXPRESSION_TAG = "expression"
"""Discriminator tag of the blocks that are plain expressions.

`BlockKind` names the kinds of block that are objects; an expression block is
a scalar, so it needs a tag of its own.
"""

ARGS_TAG = "args"
"""Discriminator tag of `ArgsBlock`, which is a code block without a `lang`."""


def _block_tag(v: Any) -> Any:
    """Select the kind of block `v` should be validated against.

    Used as the discriminator of `BlockType`. Without it, Pydantic has to try
    every member of the union in turn, and since blocks nest, the cost of
    validating a program is exponential in its nesting depth.

    A block dumped by `pdl_dumper` carries its `kind`. One written by hand does
    not, so the kind is read off the field that only blocks of that kind have,
    which is also the field that makes them required in their class definition.
    A block with none of those fields is empty.
    """
    if not isinstance(v, dict):
        return getattr(v, "kind", EXPRESSION_TAG)  # an already parsed block
    kind = v.get("kind")
    if kind is not None:
        return kind
    for field, block_kind in _BLOCK_KIND_OF_FIELD:
        if field in v:
            return block_kind
    return BlockKind.EMPTY


def _model_block_tag(v: Any) -> Any:
    """Select the platform of a model block. Discriminator of `ModelBlockType`."""
    if not isinstance(v, dict):
        return v.platform
    platform = v.get("platform")
    if platform is not None:
        return _lower(platform)
    if "processor" in v:
        return ModelPlatform.GRANITEIO
    return ModelPlatform.LITELLM


def _code_block_tag(v: Any) -> Any:
    """Select the language of a code block. Discriminator of `CodeBlockType`."""
    if not isinstance(v, dict):
        return ARGS_TAG if isinstance(v, ArgsBlock) else v.lang
    if "args" in v:
        return ARGS_TAG
    lang = _lower(v.get("lang"))
    return "python" if lang is None else lang


def _lower(value: Any) -> Any:
    return value.lower() if isinstance(value, str) else value


# The field that identifies each kind of block written without an explicit
# `kind`. `call` comes before `args` because a `call` block may also carry
# `args`.
_BLOCK_KIND_OF_FIELD: tuple[tuple[str, BlockKind], ...] = (
    ("text", BlockKind.TEXT),
    ("lastOf", BlockKind.LASTOF),
    ("array", BlockKind.ARRAY),
    ("object", BlockKind.OBJECT),
    ("sequence", BlockKind.SEQUENCE),
    ("if", BlockKind.IF),
    ("match", BlockKind.MATCH),
    ("repeat", BlockKind.REPEAT),
    ("map", BlockKind.MAP),
    ("include", BlockKind.INCLUDE),
    ("import", BlockKind.IMPORT),
    ("function", BlockKind.FUNCTION),
    ("call", BlockKind.CALL),
    ("model", BlockKind.MODEL),
    ("processor", BlockKind.MODEL),
    ("platform", BlockKind.MODEL),
    ("code", BlockKind.CODE),
    ("args", BlockKind.CODE),
    ("get", BlockKind.GET),
    ("data", BlockKind.DATA),
    ("content", BlockKind.MESSAGE),
    ("read", BlockKind.READ),
    ("factor", BlockKind.FACTOR),
    ("aggregator", BlockKind.AGGREGATOR),
    ("program", BlockKind.ERROR),
)

ModelBlockType = TypeAliasType(
    "ModelBlockType",
    Annotated[
        Union[
            Annotated[LitellmModelBlock, Tag(ModelPlatform.LITELLM)],
            Annotated[GraniteioModelBlock, Tag(ModelPlatform.GRANITEIO)],
            Annotated[OpenaiModelBlock, Tag(ModelPlatform.OPENAI)],
        ],
        Discriminator(_model_block_tag),
    ],
)
"""Model blocks, discriminated by their platform."""

CodeBlockType = TypeAliasType(
    "CodeBlockType",
    Annotated[
        Union[
            Annotated[PythonCodeBlock, Tag("python")],
            Annotated[IPythonCodeBlock, Tag("ipython")],
            Annotated[JinjaCodeBlock, Tag("jinja")],
            Annotated[PdlCodeBlock, Tag("pdl")],
            Annotated[CommandCodeBlock, Tag("command")],
            Annotated[ArgsBlock, Tag(ARGS_TAG)],
        ],
        Discriminator(_code_block_tag),
    ],
)
"""Code blocks, discriminated by their language."""

BlockType = TypeAliasType(
    "BlockType",
    Annotated[
        Union[
            Annotated[ExpressionBlock, Tag(EXPRESSION_TAG)],
            Annotated[FunctionBlock, Tag(BlockKind.FUNCTION)],
            Annotated[CallBlock, Tag(BlockKind.CALL)],
            Annotated[ModelBlockType, Tag(BlockKind.MODEL)],
            Annotated[CodeBlockType, Tag(BlockKind.CODE)],
            Annotated[GetBlock, Tag(BlockKind.GET)],
            Annotated[DataBlock, Tag(BlockKind.DATA)],
            Annotated[MessageBlock, Tag(BlockKind.MESSAGE)],
            Annotated[ReadBlock, Tag(BlockKind.READ)],
            Annotated[FactorBlock, Tag(BlockKind.FACTOR)],
            Annotated[AggregatorBlock, Tag(BlockKind.AGGREGATOR)],
            Annotated[ErrorBlock, Tag(BlockKind.ERROR)],
            Annotated[EmptyBlock, Tag(BlockKind.EMPTY)],
            Annotated[SequenceBlock, Tag(BlockKind.SEQUENCE)],
            Annotated[TextBlock, Tag(BlockKind.TEXT)],
            Annotated[LastOfBlock, Tag(BlockKind.LASTOF)],
            Annotated[ArrayBlock, Tag(BlockKind.ARRAY)],
            Annotated[ObjectBlock, Tag(BlockKind.OBJECT)],
            Annotated[IfBlock, Tag(BlockKind.IF)],
            Annotated[MatchBlock, Tag(BlockKind.MATCH)],
            Annotated[RepeatBlock, Tag(BlockKind.REPEAT)],
            Annotated[MapBlock, Tag(BlockKind.MAP)],
            Annotated[IncludeBlock, Tag(BlockKind.INCLUDE)],
            Annotated[ImportBlock, Tag(BlockKind.IMPORT)],
        ],
        Discriminator(_block_tag),
    ],
)
"""All kinds of blocks.
"""
BlockOrBlocksType: TypeAlias = BlockType | list[BlockType]  # pyright: ignore
"""Block or list of blocks.
"""


class Program(RootModel):
    """
    Prompt Declaration Language program (PDL)
    """

    root: BlockType
    """Entry point to parse a PDL program using Pydantic.
    """


class PdlBlock(RootModel):
    """Wrapper class used to generate proper JSON Schema for PDL blocks.

    This class introduces the BlockType in the generated JSON Schema,
    allowing for proper type definitions in schema documentation.
    """

    root: BlockType


class PDLException(Exception):
    def __init__(self, message):
        super().__init__(message)
        self.message = message

    @property
    def text(self) -> str:
        """The message as text, whether it is one string or a list of them.

        `PDLParseError.message` is a `list[str]`, one element per schema
        complaint, while every other subclass carries a plain string. Sites that
        interpolate `.message` directly therefore print a Python list repr for
        one kind of error and prose for another (E-LINT-001). Reading `.text`
        instead is correct for both.
        """
        if isinstance(self.message, (list, tuple)):
            return "\n".join(str(m) for m in self.message)
        return str(self.message)


class PDLImportError(PDLException):
    """Carries a fully rendered diagnostic out through the runtime-error path.

    `generate` gives a `PDLRuntimeError` a header from `located_message`, which
    would give an already-rendered diagnostic a second one. Passing `loc=None`
    does not avoid it: every re-wrap site substitutes the enclosing block's
    location (`exc.loc or loc`), so a nested import gets the prefix back on the
    way up. `PDLRuntimeError.__init__` collapses `source_exception` to the
    innermost one, so an instance of this class reaches `generate` intact however
    many times the error is re-wrapped, and that is the channel used instead.

    `message` is the rendered text, so `str(exc)` and `.text` are both the
    diagnostic; `.diagnostic` is the structured record behind it.

    Not raised on its own: it travels as the `source_exception` of a
    `PDLRuntimeError`, and the failure that produced it -- the `OSError` from
    the read -- stays reachable on that error's exception chain.
    """

    def __init__(self, diagnostic: Diagnostic):
        super().__init__(diagnostic.text)
        self.diagnostic = diagnostic


class PDLScopeError(PDLException, ValueError):
    """A value supplied to the interpreter's initial scope is malformed.

    Raised by `validate_scope`, which is re-exported from `pdl.pdl` and so is
    informally public. Inheriting `ValueError` as well as `PDLException` keeps
    every existing `except ValueError` around `validate_scope` matching; the
    added fields are what let the CLI say *which* input supplied the value.
    """

    def __init__(  # pylint: disable=too-many-arguments, too-many-positional-arguments
        self,
        message: str,
        path: list[str] | None = None,
        pattern: OptionalAny = None,
        value: OptionalAny = None,
        reason: str = "",
    ):
        super().__init__(message)
        self.path = list(path or [])
        self.pattern = pattern
        self.value = value
        self.reason = reason


class PDLRuntimeError(PDLException):
    def __init__(  # pylint: disable=too-many-arguments, too-many-positional-arguments
        self,
        message: str,
        loc: PdlLocationType | None = None,
        trace: BlockType | None = None,
        fallback: OptionalAny = None,
        source_exception: BaseException | None = None,
    ):
        super().__init__(message)
        self.loc = loc
        self.pdl__trace = trace
        self.fallback = fallback
        self.message = message
        if source_exception is not None:
            if hasattr(source_exception, "source_exception"):
                source_exception = source_exception.source_exception  # pyright: ignore
        self.source_exception = source_exception


class PDLRuntimeExpressionError(PDLRuntimeError):
    pass


class PDLRuntimeParserError(PDLRuntimeError):
    pass


class PDLRuntimeProcessBlocksError(PDLException):
    def __init__(  # pylint: disable=too-many-arguments, too-many-positional-arguments
        self,
        message: str,
        blocks: list[BlockType],
        loc: PdlLocationType | None = None,
        fallback: OptionalAny = None,
        source_exception: BaseException | None = None,
    ):
        super().__init__(message)
        self.loc = loc
        self.blocks = blocks
        self.fallback = fallback
        self.message = message
        if source_exception is not None:
            if hasattr(source_exception, "source_exception"):
                source_exception = source_exception.source_exception  # pyright: ignore
        self.source_exception = source_exception


# Default model parameter constants
MAX_NEW_TOKENS = 1024  # Maximum number of tokens to generate
MIN_NEW_TOKENS = 1  # Minimum number of tokens to generate
REPETITION_PENALTY = 1.05  # Penalty for repeating tokens
TEMPERATURE_SAMPLING = 0.7  # Temperature for sampling (higher = more random)
TOP_P_SAMPLING = 0.85  # Nucleus sampling threshold
TOP_K_SAMPLING = 50  # Top-k sampling parameter
DECODING_METHOD = "greedy"  # Default decoding method for text generation


def get_default_model_parameters() -> list[dict[str, Any]]:
    """Model-specific defaults to apply"""
    return [
        {
            "*watsonx/*": {
                "temperature": 0,
            },
        },
        {
            "*watsonx_text*": {
                "decoding_method": DECODING_METHOD,
                "max_tokens": MAX_NEW_TOKENS,
                "min_new_tokens": MIN_NEW_TOKENS,
                "repetition_penalty": REPETITION_PENALTY,
            },
        },
        # Note that Replicate may no longer support granite 3.0
        {
            "*granite-3.0*": {
                "temperature": 0,
                "roles": {
                    "system": {
                        "pre_message": "<|start_of_role|>system<|end_of_role|>",
                        "post_message": "<|end_of_text|>",
                    },
                    "user": {
                        "pre_message": "<|start_of_role|>user<|end_of_role|>",
                        "post_message": "<|end_of_text|>",
                    },
                    "assistant": {
                        "pre_message": "<|start_of_role|>assistant<|end_of_role|>",
                        "post_message": "<|end_of_text|>",
                    },
                    "available_tools": {
                        "pre_message": "<|start_of_role|>available_tools<|end_of_role|>",
                        "post_message": "<|end_of_text|>",
                    },
                    "tool_response": {
                        "pre_message": "<|start_of_role|>tool_response<|end_of_role|>",
                        "post_message": "<|end_of_text|>",
                    },
                },
                "final_prompt_value": "<|start_of_role|>assistant<|end_of_role|>",
            }
        },
        # Note that we match both granite-3.0 and 3.1 rather than using a granite-3.* wildcard
        {
            "*granite-3.1*": {
                "temperature": 0,
                "roles": {
                    "system": {
                        "pre_message": "<|start_of_role|>system<|end_of_role|>",
                        "post_message": "<|end_of_text|>",
                    },
                    "user": {
                        "pre_message": "<|start_of_role|>user<|end_of_role|>",
                        "post_message": "<|end_of_text|>",
                    },
                    "assistant": {
                        "pre_message": "<|start_of_role|>assistant<|end_of_role|>",
                        "post_message": "<|end_of_text|>",
                    },
                    "tools": {
                        "pre_message": "<|start_of_role|>tools<|end_of_role|>",
                        "post_message": "<|end_of_text|>",
                    },
                    "tool_response": {
                        "pre_message": "<|start_of_role|>tool_response<|end_of_role|>",
                        "post_message": "<|end_of_text|>",
                    },
                    "documents": {
                        "pre_message": "<|start_of_role|>documents<|end_of_role|>",
                        "post_message": "<|end_of_text|>",
                    },
                },
                "final_prompt_value": "<|start_of_role|>assistant<|end_of_role|>",
            }
        },
        {
            "*granite-3.2*": {
                "temperature": 0,
                "roles": {
                    "system": {
                        "pre_message": "<|start_of_role|>system<|end_of_role|>",
                        "post_message": "<|end_of_text|>",
                    },
                    "user": {
                        "pre_message": "<|start_of_role|>user<|end_of_role|>",
                        "post_message": "<|end_of_text|>",
                    },
                    "assistant": {
                        "pre_message": "<|start_of_role|>assistant<|end_of_role|>",
                        "post_message": "<|end_of_text|>",
                    },
                    "tools": {
                        "pre_message": "<|start_of_role|>tools<|end_of_role|>",
                        "post_message": "<|end_of_text|>",
                    },
                    "tool_response": {
                        "pre_message": "<|start_of_role|>tool_response<|end_of_role|>",
                        "post_message": "<|end_of_text|>",
                    },
                    "documents": {
                        "pre_message": "<|start_of_role|>documents<|end_of_role|>",
                        "post_message": "<|end_of_text|>",
                    },
                },
                "final_prompt_value": "<|start_of_role|>assistant<|end_of_role|>",
            }
        },
        # models on Ollama (e.g. granite-code, granite3-dense, granite3.1-dense)
        {
            "ollama/*": {
                "temperature": 0,
                "seed": 0,
            },
        },
        {
            "ollama_chat/*": {
                "temperature": 0,
                "seed": 0,
            },
        },
    ]


def get_sampling_defaults() -> list[dict[str, Any]]:
    """Model-specific defaults to apply if we are sampling."""
    return [
        {
            "*": {
                "temperature": TEMPERATURE_SAMPLING,
                "top_k": TOP_K_SAMPLING,
                "top_p": TOP_P_SAMPLING,
            }
        }
    ]
