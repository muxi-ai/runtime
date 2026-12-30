# =============================================================================
# FRONTMATTER
# =============================================================================
# Title:        Overlord - Formation-First Multi-Agent Orchestration System
# Description:  Configuration-driven AI coordination engine with intelligent agent routing
# Role:         Central orchestrator for formation-based multi-agent architectures
# Usage:        Load formation YAML files to define agents, then coordinate conversations
# Author:       Muxi Framework Team
#
# The Overlord is a formation-first orchestration system that manages multi-agent
# conversations through declarative YAML configuration. All agents, memory systems,
# and integrations are defined in formation files, promoting reproducible and
# maintainable AI architectures.
#
# Core Architecture:
#
# 1. Formation-First Design
#    - All configuration defined in formation YAML files
#    - Agents created automatically from formation specifications
#    - Centralized configuration management with secrets interpolation
#    - Environment-specific formation variants supported
#
# 2. Intelligent Agent Coordination
#    - Capability-based intelligent agent selection and routing
#    - Multi-agent conversation orchestration with context preservation
#    - Graceful fallback mechanisms for agent unavailability
#    - Consistent overlord soul across all interactions
#
# 3. Centralized Memory Systems
#    - Shared buffer memory for conversation context across agents
#    - Long-term memory with multi-user support (Memobase integration)
#    - Automatic user information extraction and context building
#    - Memory isolation and sharing controls per formation
#
# 4. External Integration Framework
#    - MCP (Model Context Protocol) server integration for tool access
#    - A2A (Agent-to-Agent) communication with external formations
#    - Secure secrets management with environment interpolation
#    - Dynamic service discovery and registration
#
# 5. Production-Ready Features
#    - Async/sync conversation modes with intelligent switching
#    - Document processing with workflow integration
#    - Comprehensive logging and observability hooks
#    - Graceful error handling and circuit breaker patterns
#
# Formation-First Usage:
#
# Basic Setup:
#   overlord = Overlord()
#   await overlord.load_formation_from_path("formation.afs")
#   response = await overlord.chat("Hello, how can you help me?")
#   # → Automatically routes to appropriate agent based on formation config
#
# Development Testing:
#   overlord = Overlord()
#   await overlord.load_formation_from_path("formation.afs")
#   response = await overlord.run_agent("Debug this code", "code-assistant")
#   # → Directly invoke specific agent for testing
#
# Formation File Structure:
#   # formation.afs
#   agents:
#     - id: assistant
#       system_message: "You are a helpful assistant"
#       llm_models:
#         - text: "openai/gpt-5.4"
#   memory:
#     buffer:
#       enabled: true
#       size: 50
#   a2a:
#     inbound:
#       enabled: true
#
# The formation-first approach ensures consistent, reproducible deployments
# while maintaining the flexibility for complex multi-agent orchestration.
# =============================================================================

import asyncio
import base64
import hashlib
import os
import re
import signal
import sys
import time
from collections import OrderedDict
from contextlib import contextmanager, suppress
from datetime import datetime
from pathlib import Path
from typing import Any, AsyncGenerator, Dict, List, Optional, Set, Tuple, Union

# Unified Response Components
from ...datatypes.clarification import (
    ClarificationConfig,
    ClarificationRequest,
    ClarificationResponse,
    ClarificationResultStatus,
    QuestionStyle,
)
from ...datatypes.exceptions import (
    AgentHasDependentsError,
    AgentNotFoundError,
    OverlordShuttingDownError,
    RegistryConfigurationError,
    SecurityViolation,
)
from ...datatypes.response import MuxiResponse
from ...datatypes.task_status import TaskStatus
from ...datatypes.workflow import ApprovalStatus, RequestAnalysis, Workflow, WorkflowStatus

# ClarificationHandler removed - using UnifiedClarificationSystem
from ...services import observability, streaming
from ...services.a2a.registry_client import A2ARegistryClient
from ...services.a2a.server import A2AServer
from ...services.classification import LocalClassifier
from ...services.llm import LLM

# Built-in MCP imports
from ...services.mcp.built_in import list_builtin_mcps
from ...services.mcp.service import MCPService
from ...services.mcp.transports.base import MCPToolFilterEmptySetError
from ...services.memory.long_term import LongTermMemory
from ...services.memory.memobase import Memobase
from ...services.memory.working import WorkingMemory

# Import multimodal integration
# Import multimodal and synthesis components
from ...services.multimodal import (
    MultiModalFusionEngine,
    TaskInputProcessor,
    TaskOutputProcessor,
    WorkflowMultiModalProcessor,
)

# Sandboxed document conversion (out-of-process anydoc / pdf-inspector / MarkItDown)
from ...services.multimodal.document_converter import (
    ATTACHMENT_CONVERTIBLE_EXTENSIONS,
    convert_document_async,
)
from ...services.scheduler.describe import describe_schedule
from ...services.scheduler.parser import ScheduleNotUnderstoodError, ScheduleUnavailableError
from ...services.scheduler.service import SchedulerService

# A2A models imported when needed
from ...services.secrets.secrets_manager import SecretsManager
from ...services.streaming import streaming_manager
from ...utils.fastjson import json
from ...utils.security import redact_message_preview, sanitize_message_preview
from ...utils.text_cleaner import clean_response_text
from ...utils.user_dirs import set_formation_id
from ..agents import Agent

# Async Orchestration Components
from ..background import RequestTracker, TimeEstimator, WebhookManager
from ..background.cancellation import RequestCancelledException
from ..background.request_tracker import RequestStatus
from ..commands import (
    CommandResolution,
    available_commands,
    parse_commands_config,
    parse_slash_command,
    resolve_command,
)
from ..credentials import CredentialHandler, CredentialResolver
from ..documents.experience import (
    DocumentAcknowledgmentGenerator,
    DocumentErrorHandler,
    DocumentSummarizer,
)

# Document Processing Components
from ..documents.storage import DocumentChunkManager, DocumentMetadataStore, DocumentReferenceSystem
from ..documents.workflow import (
    DocumentContextPreserver,
    DocumentCrossReferenceManager,
    DocumentWorkflowIntegrator,
)
from ..initialization import initialize_artifact_service

# Memory Management
from ..memory import (
    BufferMemoryManager,
    ExtractionCoordinator,
    PersistentMemoryManager,
    UserContextManager,
)

# Utility functions
from ..utils import generate_api_key

# Enhanced workflow capabilities
from ..workflow import (
    ApprovalManager,
    ProgressTracker,
    RequestAnalyzer,
    TaskDecomposer,
    WorkflowManager,
)
from ..workflow.config import (
    ComplexityConfig,
    ErrorRecoveryStrategy,
    ObservabilityConfig,
    ReplanningConfig,
    ResourceConfig,
    RetryConfig,
    RoutingConfig,
    TaskRoutingStrategy,
    TimeoutConfig,
    WorkflowBehaviorConfig,
    WorkflowConfig,
    WorkflowConfigManager,
)
from ..workflow.replanning import ReplanningCoordinator
from ..workflow.resilient_executor import ResilientWorkflowExecutor
from ..workflow.synthesis import AdvancedResponseSynthesizer, ResponseQualityAssessor
from .a2a_coordinator import A2ACoordinator

# Dynamic Agent Management
from .active_agents_tracker import ActiveAgentsTracker
from .agent_router import AgentRouter
from .chat_orchestrator import ChatOrchestrator
from .clarification import (
    UnifiedClarificationSystem,
    build_credential_clarification_request,
    parse_credential_clarification_response,
)
from .input_validation import InputLimits, InputValidationError, InputValidator
from .mcp_coordinator import MCPCoordinator
from .retry_escalation import RetryAsyncConfig, RetryEscalationCoordinator

# Configuration Management
from .secrets_manager import SecretsInterpolator

# Resilience components
# COMMENTED OUT - ResilientWorkflowManager unused, architectural issues
# from ..resilience import (
#     ResilientWorkflowManager,
#     ResilienceConfig,
# )


# Memory collections that should be created for each user/formation
MEMORY_COLLECTIONS = {
    "conversations": "Stores conversation history and context",
    "user_info": "Stores extracted user information and preferences",
    "tools": "Stores tool usage patterns and results",
    "feedback": "Stores user feedback and ratings",
    "documents": "Stores document content and metadata",
    "workflows": "Stores workflow execution history and patterns",
}

# Define success states for cleaner status checks
SUCCESS_STATES = {TaskStatus.COMPLETED, TaskStatus.DONE}
SUCCESS_STATE_VALUES = {TaskStatus.COMPLETED.value, TaskStatus.DONE.value, "completed", "done"}

# Pending-clarification type for dynamic-mode inline credential collection.
# It exists purely to carry the originating request_id across the turn that
# asks for the token and the turn that supplies it, so the follow-up closes
# the original request-tracker entry instead of orphaning it.
#
# Deliberately distinct from every clarification type dispatched in
# ``_process_sync_chat``: the collect follow-up belongs to the credential
# handler's own ``_pending`` retry loop, so it must fall through those
# branches untouched. Do not add it to any of those type lists.
CREDENTIAL_COLLECT_PENDING_TYPE = "credential_collect"


def _file_results(message: str) -> str:
    """Return the file processing results of an enhanced message, without the heading."""
    start = message.find("=== FILE PROCESSING RESULTS")
    if start == -1:
        return ""
    start = message.find("\n", start) + 1
    ends = [
        position
        for position in (
            message.find("=== RELEVANT MEMORIES ===", start),
            message.find("=== CONVERSATION CONTEXT", start),
            message.find("=== CURRENT REQUEST ===", start),
        )
        if position != -1
    ]
    return message[start : min(ends, default=len(message))].strip()


def _sections_to_preserve(message: str) -> str:
    """
    Return the file results and memories of an enhanced message.

    Clarification rebuilds the message from the conversation history. Without these
    sections it asks the user to attach a file that was already attached.
    """
    starts = [
        position
        for position in (
            message.find("=== FILE PROCESSING RESULTS"),
            message.find("=== RELEVANT MEMORIES ==="),
        )
        if position != -1
    ]
    if not starts:
        return ""

    start = min(starts)
    ends = [
        position
        for position in (
            message.find("=== CONVERSATION CONTEXT", start),
            message.find("=== CURRENT REQUEST ===", start),
        )
        if position != -1
    ]
    return message[start : min(ends, default=len(message))].rstrip() + "\n\n"


class Overlord:
    """
    Overlord for managing agents, memory, and interactions with enhanced workflow orchestration.

    The Overlord serves as the central coordination component in the Muxi Framework.
    It manages multiple agents, provides centralized memory access, handles message routing,
    coordinates user interactions, and manages external registry communication for A2A.
    The Overlord maintains buffer and long-term memory systems that can be shared across
    agents, enabling coherent multi-agent conversations.

    Enhanced with intelligent workflow orchestration capabilities including:
    - Automatic complexity analysis of user requests
    - Intelligent decomposition into multi-agent workflows
    - Plan preview with user approval workflow
    - DAG-based execution with progress tracking
    - Graceful fallback to simple agent routing

    Key responsibilities:
    - Agent lifecycle management (creation, retrieval, removal)
    - Centralized memory management
    - Intelligent message routing and workflow orchestration
    - User authentication and authorization
    - Multi-user support
    - Tool integration via MCP
    - External A2A registry integration for cross-formation communication

    Attributes:
        agents (Dict[str, Agent]): Dictionary of registered agents, keyed by agent_id
        agent_descriptions (Dict[str, str]): Descriptions of agents used for routing
        default_agent_id (Optional[str]): ID of the default agent for unrouted messages
        buffer_memory (Optional[WorkingMemory]): Working memory for recent context
        long_term_memory (Optional[Union[LongTermMemory, Memobase]]): Persistent memory system
        auto_extract_user_info (bool): Whether to automatically extract user information
        extraction_model (Optional[Model]): Model used for information extraction
        is_multi_user (bool): Whether multi-user mode is enabled
        mcp_service (MCPService): Service for managing Model Context Protocol servers
        request_timeout (int): Default timeout for MCP requests in seconds
        client_api_key (str): API key for user-level access
        admin_api_key (str): API key for admin-level access
        formation_config (Dict[str, Any]): Formation configuration including A2A settings
        external_registry_client (Optional[A2ARegistryClient]): Client for external A2A registries
        a2a_server (Optional[A2AServer]): Server for A2A formation

        # Enhanced workflow attributes
        enable_workflow_by_default (bool): Whether to enable workflow mode by default
        complexity_threshold (float): Complexity threshold for triggering workflows
        request_analyzer (RequestAnalyzer): Analyzes requests for complexity and decomposition
        task_decomposer (TaskDecomposer): Decomposes complex requests into workflows
        workflow_executor (WorkflowExecutor): Executes multi-agent workflows
        approval_manager (ApprovalManager): Manages plan approval workflows
        progress_tracker (ProgressTracker): Tracks workflow execution progress
        persona_manager (PersonaManager): Manages dynamic persona adaptation
        workflow_manager (WorkflowManager): Centralized workflow state and lifecycle management
    """

    def __init__(
        self,
        # Pre-configured services from Formation
        secrets_manager: Optional[SecretsManager] = None,
        formation_config: Optional[Dict[str, Any]] = None,
        configured_services: Optional[Dict[str, Any]] = None,
        api_keys: Optional[Dict[str, str]] = None,
        # Intelligence-specific parameters
        buffer_memory: Optional[WorkingMemory] = None,
        long_term_memory: Optional[Union[LongTermMemory, Memobase]] = None,
        auto_extract_user_info: bool = True,
        extraction_model: Optional[LLM] = None,
        request_timeout: int = 60,
        # Enhanced workflow parameters (intelligence concerns)
        enable_workflow_by_default: bool = False,
        complexity_threshold: float = 7.0,
        plan_approval_threshold: float = 7.0,
        workflow_config: Optional[WorkflowConfig] = None,
    ):
        """
        Initialize the overlord with pre-configured services from Formation.

        The overlord constructor now focuses purely on intelligence concerns.
        All operational setup (configuration loading, service initialization,
        resource management) is handled by Formation before creating the overlord.

        Args:
            secrets_manager: Pre-configured SecretsManager instance from Formation
            formation_config: Formation configuration dict from Formation
            configured_services: Pre-configured service instances from Formation
            api_keys: Pre-generated API keys from Formation

            buffer_memory: Optional buffer memory for working context across all agents.
            long_term_memory: Optional long-term memory for persistent storage across all agents.
            auto_extract_user_info: Whether to automatically extract user information from conversations.
            extraction_model: Optional model to use for automatic information extraction.
            request_timeout: Default timeout in seconds for MCP server requests.

            enable_workflow_by_default: Whether to enable intelligent workflow orchestration by default.
            complexity_threshold: Complexity threshold (1-10 scale) for automatically triggering workflow orchestration.
        """

        # ===================================================================
        # INTELLIGENCE CONCERNS - Agent management and routing
        # ===================================================================

        # Initialize agent storage and metadata (intelligence concerns)
        self.agents: Dict[str, Agent] = {}
        self.agent_descriptions: Dict[str, str] = {}  # Agent descriptions for routing
        self.agent_metadata: Dict[str, Dict[str, Any]] = {}  # Enhanced metadata
        self._agent_expertise: Dict[str, Dict[str, Any]] = {}  # Expertise registry

        # Lock for concurrent agent runtime additions
        # Note: This uses asyncio.Lock which assumes all calls occur within the same event loop.
        # Cross-thread calls are not supported - use the Formation's thread-safe methods instead.
        self._agent_add_lock = asyncio.Lock()

        # Local prototype-similarity classifier for binary pre-planning gates
        # (actionability, workflow eligibility, simple-question detection,
        # clarification context-switch / stop-intent / recall detection).
        # Lazily initialized + warmed on first use via
        # ``_get_local_classifier()`` so the runtime doesn't pay the
        # ~95 MB ONNX download cost at formation up time.
        self._local_classifier: Optional[LocalClassifier] = None
        self._local_classifier_lock = asyncio.Lock()

        # Recent document tracking for immediate context
        # Structure: {session_id: [documents]}
        # Note: This is a fast-access cache. Cleanup is handled automatically by buffer memory FIFO
        self._recent_documents_by_session: Dict[str, List[Dict[str, Any]]] = {}
        self._max_recent_documents_per_session = 10  # Default: keep last 10 documents per session
        self._default_session_id = "default"  # For requests without session_id
        self._max_sessions = 100  # Maximum number of sessions to track before LRU eviction

        # Dynamic Agent Management - Ultra-simple "delete when done" tracking
        self.active_agent_tracker = ActiveAgentsTracker()

        # Agent routing system
        self.agent_router = AgentRouter(self)

        # Use pre-initialized observability manager from Formation
        # This ensures all events go to the configured destination
        self.observability_manager = (
            configured_services.get("observability_manager") if configured_services else None
        )
        if not self.observability_manager:
            # This should never happen in normal flow - Formation always provides observability_manager
            raise RuntimeError(
                "ObservabilityManager not provided by Formation. "
                "This indicates a critical initialization error."
            )

        # Chat orchestration system
        self.chat_orchestrator = ChatOrchestrator(self)

        # Pending clarifications namespace for buffer memory KV store
        self.pending_clarification_namespace = "pending_clarification"

        # Session service history tracking for better follow-up handling
        self._session_service_history: Dict[str, Set[str]] = {}

        # MCP coordination system with configuration
        mcp_config = configured_services.get("mcp_config") if configured_services else None
        self.mcp_coordinator = MCPCoordinator(self, config=mcp_config)

        # Initialize A2A cache manager for filtering support
        from ...services.a2a.cache_manager import A2ACacheManager

        self.a2a_cache_manager = A2ACacheManager()

        # A2A coordination system with configuration
        a2a_config = configured_services.get("a2a_config") if configured_services else None
        self.a2a_coordinator = A2ACoordinator(self, config=a2a_config)

        # Initialize A2A ClientFactory for transport management
        self._initialize_a2a_client_factory()

        # Initialize unified A2A messaging
        from .a2a_messaging import UnifiedA2AMessaging

        self.unified_a2a = UnifiedA2AMessaging(self)

        # Set up callbacks for actual deletion
        self.active_agent_tracker._delete_agent = self._actually_delete_agent
        self.active_agent_tracker._shutdown_overlord = self._actually_shutdown_overlord

        # ===================================================================
        # PRE-CONFIGURED SERVICES - Accept from Formation
        # ===================================================================

        # Accept pre-configured services from Formation
        self.secrets_manager = secrets_manager
        self.formation_config = formation_config or {}
        self._configured_services = configured_services or {}

        # Extract MCP server registry that use user credentials from configured services
        self._mcp_servers_with_user_credentials = self._configured_services.get(
            "mcp_servers_with_user_credentials", {}
        )

        # Set formation_id for unified response format
        self.formation_id = self.formation_config.get("formation_id", "default-formation")
        set_formation_id(self.formation_id)

        # Initialize input validator with formation limits
        input_limits = InputLimits.from_config(self.formation_config)
        self.input_validator = InputValidator(input_limits)

        # Proactiveness foundation config (both blocks are optional; absent
        # blocks parse to None and every related hook is a no-op)
        from ..proactive import parse_proactive_config

        self._commands_config = parse_commands_config(self.formation_config.get("commands"))
        self._proactive_config = parse_proactive_config(self.formation_config.get("proactive"))
        # Proactive services are created in _async_startup after the
        # scheduler starts; None means proactive routing is not configured.
        self.user_channel_store = None
        self.notification_router = None
        self.heartbeat_service = None

        # Coding delegation service (created in _async_startup when the
        # formation declares a 'coding' block; None means no delegate_coding
        # tool is registered and the feature stays inert).
        self.delegation_service = None

        # Watch service (remote async tools; created in _async_startup when
        # the formation declares MCP servers and mcp.watch is not false;
        # None means no watch_job tool is registered).
        self.watch_service = None

        # Tuning service (self-improving formation; created in
        # _async_startup unless tuning.active is false). The MUXI.md file
        # handle is created unconditionally in the constructor: a
        # hand-written MUXI.md is injected even when the tuner is off.
        self.tuning_service = None
        self.muxi_md = None

        # Initialize credential resolver if database is configured
        self.credential_resolver = None
        if configured_services:
            db_manager = configured_services.get("db_manager")
            if db_manager and hasattr(db_manager, "AsyncSession") and db_manager.AsyncSession:
                # Get text LLM model from formation config
                llm_model = None
                try:
                    llm_config = configured_services.get("llm_config", {})
                    models_config = llm_config.get("models", [])

                    # Find the text model (guaranteed to exist by initialize_llm_config)
                    for model_config in models_config:
                        if isinstance(model_config, dict) and "text" in model_config:
                            llm_model = model_config["text"]
                            break

                    if not llm_model:
                        # This should not happen if initialize_llm_config ran successfully
                        observability.observe(
                            event_type=observability.ErrorEvents.CONFIGURATION_ERROR,
                            level=observability.EventLevel.WARNING,
                            data={"error": "Text model not found in LLM config"},
                            description="Expected text model in formation config but not found",
                        )
                except Exception as e:
                    # Log the error but don't fail - credential resolver can work without LLM
                    observability.observe(
                        event_type=observability.ErrorEvents.CONFIGURATION_ERROR,
                        level=observability.EventLevel.WARNING,
                        data={"error": str(e), "config_type": "llm_config"},
                        description=f"Error extracting text model from config: {str(e)}",
                    )

                # Check if encryption is configured
                cred_config = self.formation_config.get("user_credentials", {})
                # Support both old format (encryption_key) and new format (encryption.key/salt)
                if "encryption" in cred_config and isinstance(cred_config["encryption"], dict):
                    encryption_config = cred_config["encryption"]
                    encryption_key = encryption_config.get("key")
                    encryption_salt = encryption_config.get("salt")
                else:
                    # Backward compatibility: old format
                    encryption_key = cred_config.get("encryption_key")
                    encryption_salt = None

                # Use encrypted resolver if we have cryptography available
                try:
                    from ..credentials import EncryptedCredentialResolver

                    self.credential_resolver = EncryptedCredentialResolver(
                        async_session_maker=db_manager.AsyncSession,
                        formation_id=self.formation_id,
                        llm_model=llm_model,
                        db_manager=db_manager,
                        encryption_key=encryption_key,  # Optional custom key
                        encryption_salt=encryption_salt,  # Optional custom salt
                    )
                except ImportError:
                    # Fall back to non-encrypted resolver if cryptography not available
                    self.credential_resolver = CredentialResolver(
                        async_session_maker=db_manager.AsyncSession,
                        formation_id=self.formation_id,
                        llm_model=llm_model,
                        db_manager=db_manager,
                    )

                    pass  # REMOVED: init-phase observe() call

        # Initialize credential handler for LLM-based detection and processing
        self.credential_handler = CredentialHandler(self)

        # Accept pre-generated API keys from Formation
        api_keys = api_keys or {}
        self.client_api_key = api_keys.get("user")
        self.admin_api_key = api_keys.get("admin")

        # Track whether keys were provided or need generation
        self._client_key_auto_generated = self.client_api_key is None
        self._admin_key_auto_generated = self.admin_api_key is None

        # Generate keys if not provided by Formation
        if self.client_api_key is None:
            self.client_api_key = generate_api_key("user")
        if self.admin_api_key is None:
            self.admin_api_key = generate_api_key("admin")

        # ===================================================================
        # MEMORY COORDINATION - Intelligence concerns
        # ===================================================================

        # Use pre-initialized memory systems from Formation or provided parameters
        self.buffer_memory = (
            configured_services.get("buffer_memory") if configured_services else buffer_memory
        )
        self.long_term_memory = (
            configured_services.get("long_term_memory") if configured_services else long_term_memory
        )
        # Knowledge graph service (Memory Revamp Phase 1) - initialized by the
        # Formation alongside persistent memory; None when disabled/unavailable.
        self.knowledge_graph = (
            configured_services.get("knowledge_graph") if configured_services else None
        )

        # Captain's log service (Memory Revamp Phase 2) - initialized by the
        # Formation alongside persistent memory; None when disabled/unavailable.
        self.captains_log = configured_services.get("captains_log") if configured_services else None

        # Memory event substrate - initialized by the Formation alongside
        # persistent memory; None when disabled/unavailable. Every memory
        # write path dual-writes through it (append event + direct write).
        self.memory_events = (
            configured_services.get("memory_events") if configured_services else None
        )

        # Artifact memory (Artifact Memory Phase 1) - initialized by the
        # Formation alongside persistent memory; None when disabled or when
        # no persistent storage is configured. Captures produced artifacts
        # in the background after responses are delivered.
        self.artifact_memory = (
            configured_services.get("artifact_memory") if configured_services else None
        )

        # Knowledge index (Memory Revamp Phase 4) - the navigable memory
        # catalog injected at retrieval start; None when disabled or when
        # there is nothing to index.
        self.memory_index = configured_services.get("memory_index") if configured_services else None

        # Memory lint (Memory Revamp Phase 5) - background knowledge-store
        # audit; None unless the formation declares a memory.lint block.
        self.memory_lint = configured_services.get("memory_lint") if configured_services else None

        # Context optimization (Memory Revamp Phase 3) - created during
        # startup: the pre-compaction flush bridges the buffer's FIFO
        # eviction to the captain's log, and the pruner trims stale tool
        # results on idle session resume. Both stay None when unconfigured.
        self.precompaction_flush = None
        self.context_pruner = None

        # Configure extraction settings (intelligence concerns)
        self.auto_extract_user_info = auto_extract_user_info

        # Set extraction_model from formation config if not explicitly provided
        if extraction_model is None and self.formation_config:
            # Check for extraction_model in features section of formation config
            extraction_model = self.formation_config.get("features", {}).get(
                "extraction_model", None
            )

            # If still None, check if we should use the overlord's default LLM model
            if extraction_model is None:
                # Try to get the default model from overlord config
                overlord_config = self.formation_config.get("overlord", {})
                llm_config = overlord_config.get("llm", {})
                default_model = llm_config.get("model")
                if default_model:
                    # We'll create this model later during async initialization
                    # For now, just store the config
                    extraction_model = default_model
                else:
                    # If no overlord config, try to use the first text model from llm.models
                    try:
                        llm_models = self.formation_config.get("llm", {}).get("models", [])
                        for model_config in llm_models:
                            if isinstance(model_config, dict) and "text" in model_config:
                                extraction_model = model_config["text"]
                                break
                    except (TypeError, AttributeError) as e:
                        # Log error but continue - extraction model is optional
                        observability.observe(
                            event_type=observability.ErrorEvents.CONFIGURATION_ERROR,
                            level=observability.EventLevel.DEBUG,
                            data={"error": str(e), "config_type": "extraction_model"},
                            description=f"Could not extract text model for extraction: {str(e)}",
                        )

        self.extraction_model = extraction_model
        self.memory_extractor = None  # Will be initialized later

        # Initialize extractor if auto-extraction is enabled
        if self.auto_extract_user_info:
            from ...services.memory.extractor import MemoryExtractor

            # Store default model for extractor fallback
            self.default_model = None  # Will be set during async initialization
            self.extractor = MemoryExtractor(
                overlord=self,
                extraction_model=None,  # Will use default_model fallback
                auto_extract=True,
            )
        else:
            self.extractor = None

        # Multi-user mode configuration from Formation
        self.is_multi_user = (
            configured_services.get("is_multi_user", False) if configured_services else False
        )

        # Track message counts per user for extraction (intelligence)
        self.message_counts = {}  # Maps user_id to message count for throttling extraction

        # ===================================================================
        # WORKFLOW ORCHESTRATION - Intelligence concerns
        # ===================================================================

        # Initialize enhanced workflow capabilities (intelligence concerns)
        self.enable_workflow_by_default = enable_workflow_by_default
        self.auto_decomposition = enable_workflow_by_default  # Initialize from parameter
        self.complexity_threshold = complexity_threshold
        self.plan_approval_threshold = plan_approval_threshold

        # Create or use provided workflow configuration
        self.workflow_config = workflow_config or WorkflowConfig(
            complexity=ComplexityConfig(
                threshold=complexity_threshold,
                method="heuristic",  # Default to heuristic
            ),
            error_recovery_strategy=ErrorRecoveryStrategy.RETRY_WITH_BACKOFF,
        )

        # Initialize workflow configuration manager
        self.workflow_config_manager = WorkflowConfigManager(self.workflow_config)

        # Initialize workflow components with enhanced configuration
        # Note: extraction_model might be a string at this point, not an LLM object
        # We'll update the LLM later in _initialize_extraction_model()
        self.request_analyzer = RequestAnalyzer(
            llm=None,  # Will be set later in _initialize_extraction_model()
            complexity_method=self.workflow_config.complexity_method,
            complexity_threshold=self.workflow_config.complexity_threshold,
            complexity_weights=self.workflow_config.complexity_weights,
            # Lazy: the delegation service is created in _async_startup,
            # after this constructor. Gates the coding-delegation
            # security-override on the feature actually being configured.
            coding_delegation_configured=(
                lambda: getattr(self, "delegation_service", None) is not None
            ),
        )

        # Initialize planning filter now that request_analyzer is available
        if hasattr(self, "a2a_coordinator") and self.a2a_coordinator:
            self.a2a_coordinator.initialize_planning_filter()

        # TaskDecomposer will be initialized after MCP service is available
        self.approval_manager = ApprovalManager()
        # Use ResilientWorkflowExecutor for better error handling
        self.workflow_executor = ResilientWorkflowExecutor(
            agent_registry=self.agents, config=self.workflow_config
        )
        self.workflow_executor.overlord = self
        self.progress_tracker = ProgressTracker()

        # Initialize workflow manager for centralized workflow tracking
        self.workflow_manager = WorkflowManager()

        # Setup progress tracking
        self.workflow_executor.add_progress_callback(self.progress_tracker.update_workflow_progress)

        # Initialize SOP system placeholders - will be set up after workflow config is loaded
        self.sop_system = None
        self._sop_formation_path = None  # Store path for lazy initialization

        # ===================================================================
        # MULTIMODAL INTELLIGENCE - Intelligence concerns
        # ===================================================================

        # Initialize multimodal and synthesis components (intelligence concerns)
        self.multimodal_fusion_engine = MultiModalFusionEngine(llm=extraction_model)
        self.quality_assessor = ResponseQualityAssessor(llm=extraction_model)
        self.response_synthesizer = AdvancedResponseSynthesizer(
            llm=extraction_model, quality_assessor=self.quality_assessor
        )

        # Enhanced multimodal processors (intelligence concerns)
        self.workflow_multimodal_processor = WorkflowMultiModalProcessor(
            fusion_engine=self.multimodal_fusion_engine
        )
        self.task_input_processor = TaskInputProcessor(fusion_engine=self.multimodal_fusion_engine)
        self.task_output_processor = TaskOutputProcessor(
            fusion_engine=self.multimodal_fusion_engine
        )

        # ===================================================================
        # CACHING AND OPTIMIZATION - Intelligence concerns
        # ===================================================================

        # Caching system removed - was never actually used

        # ===================================================================
        # USER EXPERIENCE INTELLIGENCE - Intelligence concerns
        # ===================================================================

        # Intelligence components removed - using memory extractor for preferences

        # COMMENTED OUT - ResilientWorkflowManager unused, has architectural issues with workflow execution
        # See comment at line 7254-7255 where we explicitly use ResilientWorkflowExecutor instead
        # resilience_config = ResilienceConfig(**self.formation_config.get("resilience", {}))
        # self.resilient_workflow_manager = ResilientWorkflowManager(resilience_config)

        # ===================================================================
        # DOCUMENT PROCESSING INTELLIGENCE - Intelligence concerns
        # ===================================================================

        # Initialize document processing components (intelligence concerns)
        # Use pre-initialized document chunk manager from Formation
        self.document_chunker: Optional[DocumentChunkManager] = (
            configured_services.get("document_chunk_manager") if configured_services else None
        )

        self.document_metadata_store: Optional[DocumentMetadataStore] = None
        self.document_reference_system: Optional[DocumentReferenceSystem] = None
        self.document_acknowledger: Optional[DocumentAcknowledgmentGenerator] = None
        self.document_summarizer: Optional[DocumentSummarizer] = None
        self.document_error_handler: Optional[DocumentErrorHandler] = None
        self.document_workflow_integrator: Optional[DocumentWorkflowIntegrator] = None
        self.document_cross_referencer: Optional[DocumentCrossReferenceManager] = None
        self.document_context_preserver: Optional[DocumentContextPreserver] = None

        # ===================================================================
        # ASYNC REQUEST HANDLING - Intelligence concerns
        # ===================================================================

        # Use pre-initialized async components from Formation
        self.request_tracker = (
            configured_services.get("request_tracker") if configured_services else None
        )
        if not self.request_tracker:
            self.request_tracker = RequestTracker()

        self.webhook_manager = (
            configured_services.get("webhook_manager") if configured_services else None
        )
        if not self.webhook_manager:
            async_config = self.formation_config.get("async", {})
            self.webhook_manager = WebhookManager(
                default_retries=async_config.get("webhook_retries", 3),
                default_timeout=async_config.get("webhook_timeout", 10),
                signing_secret=self.admin_api_key or "",
            )

        # Time estimator is intelligence-specific, keep local initialization
        self.time_estimator = TimeEstimator(self.request_analyzer)

        # Async configuration (intelligence concerns)
        async_config = self.formation_config.get("async", {})
        self.async_threshold_seconds = async_config.get("threshold_seconds", 30)
        self.async_enable_estimation = async_config.get("enable_estimation", True)
        self.async_webhook_url = async_config.get("webhook_url")

        # Async retry escalation ("the honest loop"): a terminal sync
        # failure converts into a bounded background retry chain instead
        # of a bare error (PRD: async-retry-escalation). Config lives
        # under overlord.response.retry_async; malformed values raise
        # loudly at load time.
        _response_config = (self.formation_config.get("overlord") or {}).get("response") or {}
        self.retry_async_config = RetryAsyncConfig.from_formation_data(
            _response_config.get("retry_async")
        )
        self.retry_escalation = RetryEscalationCoordinator(self, self.retry_async_config)

        # Track background tasks to ensure they complete before shutdown
        self._background_tasks: Set[asyncio.Task] = set()

        # Get database manager from Formation if available
        self.db_manager = configured_services.get("db_manager") if configured_services else None

        # ===================================================================
        # CLARIFICATION INTELLIGENCE - Intelligence concerns
        # ===================================================================

        # Use pre-initialized clarification config from Formation
        self.clarification_config = (
            configured_services.get("clarification_config") if configured_services else None
        )
        if not self.clarification_config:
            # Fallback to defaults -- don't set max_questions so per-mode
            # defaults in _get_max_depth apply (direct=1, planning=3, etc.)
            self.clarification_config = ClarificationConfig(style=QuestionStyle.CONVERSATIONAL)

        # Create the unified clarification system
        self.clarification = UnifiedClarificationSystem(self)

        observability.observe(
            event_type=observability.SystemEvents.SERVICE_STARTED,
            level=observability.EventLevel.INFO,
            data={"service": "clarification", "components": ["unified_system"]},
            description="Clarification system initialized with unified components",
        )
        # ===================================================================
        # SERVICE REFERENCES - References to pre-configured services
        # ===================================================================

        # Service references (will be configured from Formation)
        self.external_registry_client: Optional[A2ARegistryClient] = None
        self.inbound_registry_client: Optional[A2ARegistryClient] = None
        self.a2a_server: Optional[A2AServer] = None
        # a2a_cache_manager will be initialized earlier in __init__ at line 385
        self.mcp_service = MCPService.get_instance()  # Get existing instance
        self.scheduler_service: Optional[SchedulerService] = None
        # Remote knowledge re-sync service (Phase 3). Created only when an
        # agent declares url-based knowledge sources; None otherwise.
        self.knowledge_sync_service: Optional[Any] = None

        # Initialize TaskDecomposer now that MCP service is available
        self.task_decomposer = TaskDecomposer(
            llm=None,
            agent_registry=self.agents,
            mcp_service=self.mcp_service,
            skill_manager=getattr(self, "skill_manager", None),
        )

        # Wire workflow-level replanning now that the decomposer exists
        # (no-op unless overlord.workflow.replanning.enabled is true)
        self._sync_replanning_coordinator()

        # Initialize agent tracking for delayed external registration
        self.pending_external_registrations = set()

        # Set request timeout
        self.request_timeout = request_timeout

        # Initialize clarification tracking with TTL
        self._clarification_ttl_seconds = 3600  # 1 hour TTL for pending clarifications
        self._clarification_cleanup_interval_seconds = 300  # 5 minutes cleanup check interval
        self._clarification_cleanup_task: Optional[asyncio.Task] = None

        # ===================================================================
        # INTELLIGENCE COORDINATORS - Intelligence concerns
        # ===================================================================

        # Initialize intelligence coordination managers
        self.secrets_interpolator = SecretsInterpolator(self)
        self.buffer_memory_manager = BufferMemoryManager(self)
        self.persistent_memory_manager = PersistentMemoryManager(self)
        self.user_context_manager = UserContextManager(self)
        self.extraction_coordinator = ExtractionCoordinator(self)

        # Memory ingestion pipeline (Memory Ingestion Phase 3a): the accept
        # + processing service behind POST /v1/memories. Construction is
        # cheap (config parse only); the classifier and event substrate it
        # rides are resolved lazily per request.
        from ...services.memory.ingest import MemoryIngestionService

        self.memory_ingestion = MemoryIngestionService(self)

        # Memory synthesis cadences (Memory Ingestion maturation): created
        # in start_background_services only when memory.ingestion is
        # configured -- inert otherwise (pinned by unit test).
        self.memory_synthesis = None

        # Memory distillery intake (Memory Distillery Phase 3b): the
        # verify + accept service behind POST /v1/memories/distilled.
        # Construction is cheap (config parse only) and the service stays
        # inert (routes 503) unless memory.distillery.enabled is set, so
        # formations without distillery config are untouched.
        from ...services.memory.distillery import MemoryDistilleryService

        self.memory_distillery = MemoryDistilleryService(self)

        # ===================================================================
        # INTELLIGENCE MODELS AND CACHE - Intelligence concerns
        # ===================================================================

        # Initialize model cache and capability models for intelligence routing
        self._model_cache: Dict[str, LLM] = {}
        self._capability_models: Dict[str, str] = {}

        # Semantic model aliases (llm.aliases) and per-request model overrides
        # (hierarchical model selection: trigger frontmatter -> chat request).
        # The override registry is bounded; entries are evicted FIFO.
        self._model_aliases: Dict[str, str] = {}
        self._request_model_overrides: "OrderedDict[str, str]" = OrderedDict()

        # Load overlord soul (intelligence concerns)
        self._load_soul()

        # MUXI.md -- the formation's CLAUDE.md, sibling of SOUL.md
        # (Self-Improving Formation PRD). The handle re-reads on mtime
        # change, so hand edits and POST /tuning replacements take effect
        # on the next turn without a restart.
        from ...services.tuning import MuxiMdFile

        self.muxi_md = MuxiMdFile(
            self._configured_services.get("formation_path") if self._configured_services else None
        )

        # ===================================================================
        # POST-INITIALIZATION SETUP
        # ===================================================================

        # Memory extractor is now initialized by Formation

        # NOTE: Service initialization will be handled by Formation
        # The overlord constructor now focuses purely on intelligence setup

    def _create_tracked_task(self, coro, name: Optional[str] = None) -> asyncio.Task:
        """Create a task and track it for proper cleanup during shutdown."""

        task = asyncio.create_task(coro)
        if name:
            task.set_name(name)

        # Track the task
        self._background_tasks.add(task)

        # Log task creation
        observability.observe(
            event_type=observability.SystemEvents.SERVICE_STARTED,  # Use existing event type
            level=observability.EventLevel.DEBUG,
            data={
                "task_name": name or "unnamed",
                "total_tasks": len(self._background_tasks),
            },
            description=f"Created tracked background task: {name or 'unnamed'}",
        )

        # Remove from set when done
        def task_done_callback(task):
            self._background_tasks.discard(task)

            # Check if task had an exception
            exception_str = None
            try:
                if task.exception():
                    exception_str = str(task.exception())
            except asyncio.CancelledError:
                # SystemEvents.CANCELLED (task)
                exception_str = "CancelledError"
            except Exception as e:
                exception_str = str(e)

            # Log task completion
            observability.observe(
                event_type=observability.SystemEvents.SERVICE_STARTED,  # Reuse existing event type
                level=(
                    observability.EventLevel.DEBUG
                    if not exception_str
                    else observability.EventLevel.ERROR
                ),
                data={
                    "task_name": task.get_name() if hasattr(task, "get_name") else "unnamed",
                    "remaining_tasks": len(self._background_tasks),
                    "exception": exception_str,
                    "completed": True,  # Indicate this is a completion event
                },
                description=(
                    "Background task completed: "
                    f"{task.get_name() if hasattr(task, 'get_name') else 'unnamed'}"
                ),
            )

        task.add_done_callback(task_done_callback)

        return task

    @staticmethod
    def _filter_llm_settings(settings_dict: Dict[str, Any]) -> Dict[str, Any]:
        """
        Filter out LLM settings that should be set explicitly.

        Removes 'temperature' and 'max_tokens' from settings to avoid duplicate
        kwargs when creating models with explicit values for these parameters.

        Args:
            settings_dict: Original settings dictionary

        Returns:
            Filtered settings dictionary (empty dict if input is None/empty)
        """
        if not settings_dict:
            return {}
        return {k: v for k, v in settings_dict.items() if k not in ["temperature", "max_tokens"]}

    async def _wait_for_background_tasks(self, timeout: float = 30.0):
        """Wait for all background tasks to complete with timeout."""
        if not self._background_tasks:
            return

        # Create a copy to avoid modification during iteration
        tasks = list(self._background_tasks)

        try:
            # Wait for all tasks with timeout
            await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), timeout=timeout)
        except asyncio.TimeoutError:
            # Cancel remaining tasks
            for task in tasks:
                if not task.done():
                    task.cancel()

            # Wait for cancellation to complete
            await asyncio.gather(*tasks, return_exceptions=True)

    def start(self) -> None:
        """Start all overlord services including cache manager."""
        try:
            # Check if we're already in an event loop
            try:
                loop = asyncio.get_running_loop()
                # We're in an event loop, schedule the async startup as a task
                startup_task = loop.create_task(self._async_startup(persistent_loop=True))
                # Store the task so we can wait for it if needed
                self._startup_task = startup_task
            except RuntimeError:
                # No event loop running, we can use asyncio.run()
                # Note: persistent_loop=False because asyncio.run() destroys
                # background tasks when the coroutine returns.
                asyncio.run(self._async_startup(persistent_loop=False))
                self._startup_task = None

        except Exception:
            #  ErrorEvents.INTERNAL_ERROR (overlord)
            raise

    def _ensure_sop_system(self) -> bool:
        """Lazily initialize SOP system if needed.

        Returns:
            True if SOP system is available, False otherwise
        """

        # If already initialized, return its status
        if self.sop_system is not None:
            return self.sop_system.enabled

        # If no path stored, can't initialize
        if not self._sop_formation_path:
            return False

        # Try to initialize now
        try:
            from muxi.runtime.formation.workflow.sops import SOPSystem

            self.sop_system = SOPSystem(Path(self._sop_formation_path))

            if self.sop_system.enabled:
                observability.observe(
                    event_type=observability.SystemEvents.SERVICE_STARTED,
                    level=observability.EventLevel.INFO,
                    data={
                        "service": "sop_system",
                        "sop_count": len(self.sop_system.sops),
                        "formation_path": str(self._sop_formation_path),
                        "lazy_init": True,
                    },
                    description=f"SOP system lazily initialized with {len(self.sop_system.sops)} SOPs",
                )
                return True
            else:
                return False

        except Exception as e:
            observability.observe(
                event_type=observability.ErrorEvents.SOP_INITIALIZATION_FAILED,
                level=observability.EventLevel.WARNING,
                data={
                    "service": "sop_system",
                    "error": str(e),
                    "formation_path": str(self._sop_formation_path),
                },
                description=f"Failed to initialize SOP system: {e}",
            )
            self.sop_system = None
            return False

    async def _find_relevant_sop(self, message: str) -> Optional[Dict]:
        """Find relevant SOP for the given message.

        Args:
            message: The user message to find SOPs for

        Returns:
            Relevant SOP dict if found and passes relevance filtering, None otherwise
        """
        try:
            # Check if SOP system is available
            if not self._ensure_sop_system():
                return None

            # GBAC Phase 3: exclude SOPs the requesting user's groups don't
            # permit. Over-fetch a few candidates so a denied top match
            # doesn't hide a permitted lower-ranked one; no-op when no
            # permissions are set (no groups/ directory).
            from ...services.gbac import enforcement as gbac

            permissions = gbac.get_current_permissions()
            top_k = 1 if permissions is None else 5

            # Search for relevant SOPs
            relevant_sops = await self.sop_system.find_relevant_sops(message, top_k=top_k)
            if permissions is not None and relevant_sops:
                allowed = set(gbac.filter_ids("sops", [sop["id"] for sop in relevant_sops]))
                relevant_sops = [sop for sop in relevant_sops if sop["id"] in allowed]
            relevant_sop = relevant_sops[0] if relevant_sops else None

            # Filter out low-relevance SOPs
            # Semantic search scores are 0-1, tag-based scores are >= 1
            # (name match = 2 points, each tag match = 1 point)
            if relevant_sop:
                relevance_score = relevant_sop.get("relevance_score", 0)
                if relevance_score < 0.7:
                    # Low semantic relevance, ignore
                    relevant_sop = None

            # Log SOP discovery
            if relevant_sop:
                observability.observe(
                    observability.ConversationEvents.SOP_MATCHED,
                    observability.EventLevel.INFO,
                    {
                        "sop_id": relevant_sop["id"],
                        "sop_name": relevant_sop["name"],
                        "relevance_score": relevant_sop.get("relevance_score", 0),
                        "mode": relevant_sop.get("mode", "template"),
                        "message_preview": redact_message_preview(message, 100),
                    },
                    description=f"Matched SOP '{relevant_sop['name']}' for request",
                )

            return relevant_sop

        except Exception as e:
            # Log error but don't block execution
            observability.observe(
                event_type=observability.ErrorEvents.INTERNAL_ERROR,
                level=observability.EventLevel.WARNING,
                data={
                    "error": str(e),
                    "phase": "sop_detection",
                    "message_preview": redact_message_preview(message, 100),
                },
                description=f"Failed to find relevant SOP: {str(e)}",
            )
            return None

    async def _async_startup(self, persistent_loop: bool = True) -> None:
        """Async startup logic extracted to a separate method.

        Args:
            persistent_loop: True when running inside a long-lived event loop
                (e.g. uvicorn), False when called via asyncio.run() which
                destroys background tasks on return. When False, background
                tasks like the cleanup loop are deferred to the server lifespan.
        """
        # Services are now initialized by Formation before Overlord creation
        # Only handle intelligence-specific initialization here

        # Start request tracker cleanup loop only in a persistent event loop.
        # Under asyncio.run(), background tasks are destroyed when the
        # coroutine returns, so the server lifespan starts it instead.
        if self.request_tracker and persistent_loop:
            self.request_tracker.start_cleanup_loop()

        # LLM configuration is already initialized by Formation
        # Just copy the configuration for local use
        if hasattr(self, "_configured_services") and self._configured_services:
            llm_config = self._configured_services.get("llm_config", {})
            self._model_cache = {}
            self._capability_models = {}

            # Process models by capability
            models_config = llm_config.get("models", [])
            for model_config in models_config:
                for capability, model_name in model_config.items():
                    if capability in ["api_key", "settings"]:
                        continue
                    self._capability_models[capability] = {
                        "model": model_name,
                        "api_key": model_config.get("api_key"),
                        "settings": model_config.get("settings", {}),
                    }

            self._global_llm_settings = llm_config.get("settings", {})
            self._global_api_keys = llm_config.get("api_keys", {})
            self._model_aliases = llm_config.get("aliases", {}) or {}

        # Initialize the routing model (async) - now that LLM config is ready
        await self._initialize_routing_model()

        # Initialize the extraction model (async) if configured
        await self._initialize_extraction_model()

        # Cache manager is already started by Formation
        # No need to start it again

        # Observability system is already initialized and ready (no async start needed)

        # Pre-warm the local prototype-similarity classifier. The first
        # touch of ``_get_local_classifier`` downloads / loads the ONNX
        # weights and computes prototype centroids — typically ~1 s on a
        # warm HuggingFace cache, ~10 s on a cold one. Doing it here
        # moves that cost out of the first user request's critical path,
        # where it would otherwise show up as ~10 s added latency on the
        # very first chat turn (visible in the demo as "the first reply
        # takes forever"). Failures are non-fatal: the gates that use
        # the classifier already have safe fallback defaults at each
        # classify call site, so a transient HF outage degrades to the
        # legacy LLM-call path rather than taking the runtime down.
        try:
            await self._get_local_classifier()
        except Exception as e:
            observability.observe(
                event_type=observability.ErrorEvents.INTERNAL_ERROR,
                level=observability.EventLevel.WARNING,
                data={
                    "service": "local_classifier",
                    "stage": "startup_preload",
                    "error_type": type(e).__name__,
                    "error": str(e),
                },
                description=(
                    f"Local classifier preload failed at startup; will retry "
                    f"lazily on first request: {e}"
                ),
            )

        # Load agents from formation configuration
        # Load agents from formation's pre-processed configuration
        await self._load_agents_from_formation()

        # Initialize SOP system indexing if enabled
        if self._ensure_sop_system():
            try:
                await self.sop_system.initialize_index()
                observability.observe(
                    event_type=observability.SystemEvents.SERVICE_STARTED,
                    level=observability.EventLevel.INFO,
                    data={
                        "service": "sop_indexing",
                        "sop_count": len(self.sop_system.sops),
                        "indexed": True,
                    },
                    description="SOP system indexed for semantic search",
                )
            except Exception as e:
                # Log but don't fail startup if SOP indexing fails
                observability.observe(
                    event_type=observability.ErrorEvents.INTERNAL_ERROR,
                    level=observability.EventLevel.WARNING,
                    data={
                        "service": "sop_indexing",
                        "error": str(e),
                    },
                    description=f"SOP indexing failed (will retry on first search): {e}",
                )

        # Initialize registry client if external registry is configured
        if self.a2a_coordinator.external_registry_enabled:
            # Get registry URLs from configuration
            inbound_registries = (
                self.formation_config.get("a2a", {}).get("inbound", {}).get("registries", [])
            )
            outbound_registries = (
                self.formation_config.get("a2a", {}).get("outbound", {}).get("registries", [])
            )

            # Use inbound registries for agent registration, fall back to outbound if not specified
            registry_urls = inbound_registries or outbound_registries

            if registry_urls:
                try:
                    # Use SDK implementation directly (no more backward compatibility)
                    self.inbound_registry_client = A2ARegistryClient(registries=registry_urls)
                    observability.observe(
                        event_type=observability.SystemEvents.A2A_REGISTRY_CONNECTED,
                        level=observability.EventLevel.INFO,
                        data={"registries": registry_urls, "implementation": "SDK"},
                        description=(
                            f"Initialized SDK registry client "
                            f"with {len(registry_urls)} registries"
                        ),
                    )

                    # Print one line per registry for traceability
                    from ...datatypes.observability import InitEventFormatter

                    for registry_url in registry_urls:
                        # Extract just the host:port or domain from URL for display
                        display_url = (
                            registry_url.replace("http://", "").replace("https://", "").rstrip("/")
                        )
                        print(
                            InitEventFormatter.format_ok(
                                f"Connected to A2A registry at {display_url}", ""
                            )
                        )

                    # Optional summary line if multiple registries
                    if len(registry_urls) > 1:
                        print(
                            InitEventFormatter.format_info(
                                f"{len(registry_urls)} A2A registries connected and ready", ""
                            )
                        )

                    # Check registry health according to startup policy
                    if hasattr(self.a2a_coordinator, "config") and self.a2a_coordinator.config:
                        a2a_config = self.a2a_coordinator.config

                        # Collect all registry configs for policy checking
                        all_registry_configs = []
                        for reg in a2a_config.registries:
                            if hasattr(reg, "__dict__"):
                                # RegistryConfig object
                                all_registry_configs.append(
                                    {
                                        "url": reg.url,
                                        "required": reg.required,
                                        "health_check_timeout_seconds": reg.health_check_timeout_seconds,
                                    }
                                )
                            elif isinstance(reg, dict):
                                all_registry_configs.append(reg)
                            else:
                                # String URL
                                all_registry_configs.append({"url": str(reg), "required": False})

                        # Check registries with configured policy
                        should_continue, health_status = (
                            await self.inbound_registry_client.check_registries_with_policy(
                                startup_policy=a2a_config.startup_policy,
                                retry_timeout_seconds=a2a_config.retry_timeout_seconds,
                                registry_configs=all_registry_configs,
                            )
                        )

                        if not should_continue:
                            # Formation should not start due to registry failures
                            unreachable_registries = [
                                url for url, is_healthy in health_status.items() if not is_healthy
                            ]

                            # Log for observability
                            observability.observe(
                                event_type=observability.ErrorEvents.CONFIGURATION_ERROR,
                                level=observability.EventLevel.ERROR,
                                data={
                                    "startup_policy": a2a_config.startup_policy,
                                    "health_status": health_status,
                                    "registry_configs": all_registry_configs,
                                },
                                description=(
                                    f"Formation startup aborted: Required registries are "
                                    f"unreachable (policy: {a2a_config.startup_policy})"
                                ),
                            )

                            # Raise a special exception with user-friendly formatting
                            raise RegistryConfigurationError(
                                policy=a2a_config.startup_policy,
                                unreachable_registries=unreachable_registries,
                            )

                        # Log health status for monitoring
                        healthy_count = sum(
                            1 for is_healthy in health_status.values() if is_healthy
                        )
                        unhealthy_count = len(health_status) - healthy_count

                        observability.observe(
                            event_type=observability.SystemEvents.A2A_HEALTH_CHECK_COMPLETED,
                            level=(
                                observability.EventLevel.INFO
                                if healthy_count > 0
                                else observability.EventLevel.WARNING
                            ),
                            data={
                                "healthy_registries": healthy_count,
                                "unhealthy_registries": unhealthy_count,
                                "health_status": health_status,
                                "startup_policy": a2a_config.startup_policy,
                            },
                            description=f"Registry health check complete: {healthy_count}/{len(health_status)} healthy",
                        )

                    # Process pending external agent registrations
                    if (
                        hasattr(self, "pending_external_registrations")
                        and self.pending_external_registrations
                    ):
                        await self.a2a_coordinator.process_pending_registrations()

                except RuntimeError:
                    # Re-raise RuntimeError for policy failures
                    raise
                except RegistryConfigurationError:
                    # Re-raise registry configuration errors - these are critical
                    raise
                except Exception as e:
                    # Log error but don't fail startup - formation can work without external registry
                    observability.observe(
                        event_type=observability.ErrorEvents.A2A_MESSAGE_HANDLING_FAILED,
                        level=observability.EventLevel.WARNING,
                        data={
                            "error": str(e),
                            "error_type": type(e).__name__,
                            "registries": registry_urls,
                            "operation": "registry_client_init",
                        },
                        description=(
                            f"Failed to initialize external registry client: {str(e)}. "
                            "Formation will continue without external A2A."
                        ),
                    )
                    # Set to None to indicate registry is not available
                    self.inbound_registry_client = None

        # Update TaskDecomposer with loaded agents
        if hasattr(self, "task_decomposer") and self.task_decomposer:
            self.task_decomposer.agent_registry = self.agents

        # Update workflow executor with loaded agents
        if hasattr(self, "workflow_executor") and self.workflow_executor:
            self.workflow_executor.agent_registry = self.agents

        # Document processing configuration is now initialized by Formation
        if hasattr(self, "_configured_services") and self._configured_services:
            self.document_processing_config = self._configured_services.get(
                "document_processing_config"
            )
            self.document_chunker = self._configured_services.get("document_chunker")

        # A2A services are now initialized by Formation
        # Start A2A formation server if coordinator exists
        if hasattr(self, "a2a_coordinator") and self.a2a_coordinator:
            await self.a2a_coordinator._start_a2a_server()

        # Process pending external agent registrations if available
        if (
            hasattr(self, "inbound_registry_client")
            and self.inbound_registry_client
            and hasattr(self, "pending_external_registrations")
        ):
            await self.a2a_coordinator.process_pending_registrations()

        # MCP servers are now registered by Formation in its event loop
        # Just get the MCP service from configured services
        if hasattr(self, "_configured_services") and self._configured_services:
            mcp_service = self._configured_services.get("mcp_service")
            if mcp_service:
                self.mcp_service = mcp_service
                self.mcp_coordinator = mcp_service  # Alias for compatibility
                observability.observe(
                    event_type=observability.SystemEvents.SERVICE_STARTED,
                    level=observability.EventLevel.INFO,
                    data={"service": "mcp", "source": "formation"},
                    description="MCP service received from Formation",
                )

        # Initialize artifact service
        formation_instance = getattr(self, "_formation_instance", None)
        if formation_instance:
            try:
                await initialize_artifact_service(formation_instance, self)
                observability.observe(
                    event_type=observability.SystemEvents.SERVICE_STARTED,
                    level=observability.EventLevel.INFO,
                    data={"service": "artifact"},
                    description="Artifact service initialized",
                )
            except Exception as e:
                observability.observe(
                    event_type=observability.ErrorEvents.INTERNAL_ERROR,
                    level=observability.EventLevel.ERROR,
                    data={"service": "artifact", "error": str(e)},
                    description=f"Failed to initialize artifact service: {e}",
                )
                # Continue execution even if artifact service fails
        else:
            observability.observe(
                event_type=observability.ErrorEvents.WARNING,
                level=observability.EventLevel.WARNING,
                data={"service": "artifact"},
                description="Artifact service not initialized: formation instance not available",
            )

        # Update clarification system components with actual services
        # Update with actual LLM model
        if hasattr(self, "_capability_models") and self._capability_models.get("text"):
            text_config = self._capability_models.get("text")
            if isinstance(text_config, dict) and "model" in text_config:
                # Create actual LLM instance for clarification
                try:
                    # Legacy clarification components have been replaced by UnifiedClarificationSystem
                    # The unified system gets its LLM reference directly from overlord
                    # No separate clarification_llm instance needed
                    observability.observe(
                        event_type=observability.SystemEvents.SERVICE_STARTED,
                        level=observability.EventLevel.INFO,
                        data={"service": "clarification_llm", "model": text_config["model"]},
                        description=f"Created LLM for clarification: {text_config['model']}",
                    )
                except Exception as e:
                    observability.observe(
                        event_type=observability.ErrorEvents.SERVICE_UNAVAILABLE,
                        level=observability.EventLevel.WARNING,
                        data={"error": str(e)},
                        description=f"Failed to create clarification LLM: {e}",
                    )

        # Legacy clarification components have been replaced by UnifiedClarificationSystem
        # No additional manager updates needed

        observability.observe(
            event_type=observability.SystemEvents.OPERATION_COMPLETED,
            level=observability.EventLevel.DEBUG,
            data={
                "operation": "clarification_service_update",
                "service": "clarification",
                "updated_components": ["llm", "managers"],
            },
            description="Clarification system updated with actual services",
        )

        # Start scheduler service if enabled
        if hasattr(self, "formation_config") and self.formation_config.get("scheduler", {}).get(
            "enabled", False
        ):
            # Validate that database connection is available for scheduler
            if not hasattr(self, "db_manager") or not self.db_manager:
                raise ValueError(
                    "Scheduler is enabled but no database connection is configured. "
                    "Please configure 'memory.persistent.connection_string' in formation.afs "
                    "or disable scheduler with 'scheduler.enabled: false'"
                )

            self.scheduler_service = await SchedulerService.get_instance(self)
            await self.scheduler_service.start()

        # Initialize proactive services (notification routing + heartbeat)
        # after the scheduler so the heartbeat can register with its loop.
        # No-op for formations without a 'proactive' block.
        self._initialize_proactive_services()

        # Start the coding delegation service after the proactive services
        # so completion re-entry can deliver through the notification
        # router. No-op for formations without a 'coding' block.
        await self._initialize_delegation_service()

        # Start the watch service (remote async tools) right after the
        # delegation service for the same reason: completion re-entry
        # delivers through the notification router. No-op for formations
        # without declared MCP servers (or 'mcp: { watch: false }').
        await self._initialize_watch_service()

        # Start the tuning loop (self-improving formation). On by default;
        # no-op only when 'tuning: {active: false}'.
        self._initialize_tuning_service()

        # Register periodic re-sync of remote knowledge sources (Phase 3)
        # after the scheduler for the same reason. No-op for formations
        # without url-based knowledge sources.
        self._initialize_knowledge_sync_service()

        # Register the memory synthesis cadences (Memory Ingestion
        # maturation) on the same scheduler loop. No-op for formations
        # without a memory.ingestion block.
        self._initialize_memory_synthesis()

        # Start the knowledge graph periodic extraction loop now that the
        # extraction/default model is resolved. The getter is evaluated per
        # run so the loop always uses the current capability model.
        if getattr(self, "knowledge_graph", None):
            self.knowledge_graph.start_periodic_extraction(
                lambda: getattr(self, "default_model", None)
            )

        # Start the captain's log summarization loop (Memory Revamp Phase 2).
        # The digest resolves its model the way flat-fact extraction does:
        # the extraction capability model with the default model as fallback.
        if getattr(self, "captains_log", None):
            self.captains_log.start(
                lambda: getattr(self, "extraction_model", None)
                or getattr(self, "default_model", None)
            )

        # Start the memory event substrate's retention hard-purge loop.
        if getattr(self, "memory_events", None):
            self.memory_events.start()

        # Start the artifact memory retention sweep loop (Artifact Memory
        # Phase 1). No-op for formations without a retention duration.
        if getattr(self, "artifact_memory", None):
            self.artifact_memory.start()

        # Start the memory lint background loop (Memory Revamp Phase 5).
        # Only present when the formation declares a memory.lint block.
        if getattr(self, "memory_lint", None):
            self.memory_lint.start()

        # Context optimization (Memory Revamp Phase 3): attach the
        # pre-compaction flush to the buffer's eviction path (silent turn
        # through the captain's log digest before FIFO drops items), and
        # create the cache-TTL context pruner when memory.pruning is
        # configured. Both are failure-isolated and inert when off.
        self._initialize_context_optimization()

        # Populate formation capabilities after all services are loaded
        self._populate_formation_capabilities()

        #  SystemEvents.STARTED (overlord)

    def _initialize_context_optimization(self) -> None:
        """
        Create the Phase 3 context-optimization services (Memory Revamp).

        Pre-compaction flush: attached when the captain's log and buffer
        memory both exist and ``memory.compaction.flush_enabled`` is not
        false -- at-risk buffer items run a silent digest turn before FIFO
        eviction can drop them. Cache-TTL pruner: created only when the
        formation declares a ``memory.pruning`` block (inert otherwise).
        Failure-isolated: an initialization error leaves both off.
        """
        memory_config = (
            self.formation_config.get("memory", {}) if self.formation_config else {}
        ) or {}

        try:
            compaction_config = memory_config.get("compaction", {}) or {}
            if getattr(self, "captains_log", None) and self.buffer_memory is not None:
                from ...services.memory.flush import PreCompactionFlushService

                flush = PreCompactionFlushService(self.captains_log, compaction_config)
                if flush.enabled:
                    flush.attach(
                        self.buffer_memory,
                        lambda: getattr(self, "extraction_model", None)
                        or getattr(self, "default_model", None),
                    )
                    self.precompaction_flush = flush
        except Exception as e:
            observability.observe(
                event_type=observability.ErrorEvents.MEMORY_INITIALIZATION_FAILED,
                level=observability.EventLevel.WARNING,
                data={"error": str(e), "service": "precompaction_flush"},
                description=f"Failed to initialize pre-compaction flush: {e}",
            )

        try:
            pruning_config = memory_config.get("pruning")
            if isinstance(pruning_config, dict) and pruning_config:
                from ...services.memory.pruning import ContextPruner

                self.context_pruner = ContextPruner(pruning_config)
        except Exception as e:
            observability.observe(
                event_type=observability.ErrorEvents.MEMORY_INITIALIZATION_FAILED,
                level=observability.EventLevel.WARNING,
                data={"error": str(e), "service": "context_pruner"},
                description=f"Failed to initialize context pruner: {e}",
            )

    async def _initialize_delegation_service(self) -> None:
        """
        Create + start the coding DelegationService (coding-agent delegation).

        Inert when unconfigured: formations without a 'coding' block get no
        service and no delegate_coding tool (pinned by unit test). The
        parsed config arrives from Formation._setup_coding via the
        configured-services bundle -- every fail-fast check already ran at
        formation load.
        """
        coding_config = (
            self._configured_services.get("coding_config") if self._configured_services else None
        )
        if coding_config is None:
            return

        from ...datatypes.observability import InitEventFormatter
        from ...services.coding import DelegationService

        formation_dir = (
            self._configured_services.get("formation_path") if self._configured_services else None
        )
        self.delegation_service = DelegationService(
            config=coding_config,
            overlord=self,
            formation_dir=formation_dir,
        )
        await self.delegation_service.start()

        print(
            InitEventFormatter.format_ok(
                "Coding delegation initialized",
                f"client {coding_config.client or 'inline'}, "
                f"{len(coding_config.workdirs)} workdir root(s), "
                f"cleanup {coding_config.cleanup}",
            )
        )

    async def _initialize_watch_service(self) -> None:
        """
        Create + start the WatchService (remote async tools).

        Inert when unconfigured: formations without declared MCP servers
        (or with the 'mcp: { watch: false }' escape hatch) get no service
        and no watch_job tool. The parsed config arrives from
        Formation._setup_mcp_config via the configured-services bundle --
        every fail-fast check already ran at formation load.
        """
        watch_config = (
            self._configured_services.get("watch_config") if self._configured_services else None
        )
        if watch_config is None:
            return

        from ...datatypes.observability import InitEventFormatter
        from ...services.watch import WatchService

        self.watch_service = WatchService(config=watch_config, overlord=self)
        await self.watch_service.start()

        print(
            InitEventFormatter.format_ok(
                "Watch service initialized",
                f"interval {int(watch_config.interval_seconds)}s, "
                f"timeout {int(watch_config.timeout_seconds)}s, "
                f"max {watch_config.max_concurrent} watch(es)/user",
            )
        )

    def _initialize_tuning_service(self) -> None:
        """
        Create + start the TuningService (self-improving formation).

        On by default: an absent 'tuning:' block means the loop runs with
        defaults; 'tuning: {active: false}' means no service (the event
        spool stays within its cap and is otherwise inert). Digested spool
        segments are deleted unless the formation's yaml declares its own
        file transport -- then the files are the dev's and their rotation
        config governs.
        """
        tuning_config = (
            self._configured_services.get("tuning_config") if self._configured_services else None
        )
        if tuning_config is None:
            from ...services.tuning import TuningConfig

            tuning_config = TuningConfig()
        if not tuning_config.active:
            return

        from ...datatypes.observability import InitEventFormatter
        from ...services.tuning import TuningService, yaml_declares_file_transport

        logging_config = (
            self._configured_services.get("logging_config") if self._configured_services else None
        ) or {}
        self.tuning_service = TuningService(
            config=tuning_config,
            overlord=self,
            keep_spool_segments=yaml_declares_file_transport(logging_config),
        )
        self.tuning_service.start(
            lambda: getattr(self, "extraction_model", None) or getattr(self, "default_model", None)
        )

        print(
            InitEventFormatter.format_ok(
                "Tuning loop initialized",
                f"every {tuning_config.interval_hours:g}h, "
                f"auto_apply {str(tuning_config.auto_apply).lower()}",
            )
        )

    def _initialize_proactive_services(self) -> None:
        """
        Create the proactive foundation services (Proactiveness Phase 1).

        Creates the user channel store and notification router when the
        formation declares a 'proactive' block, and registers the heartbeat
        with the scheduler's worker loop when enabled. Formations without
        the block are completely unaffected (all services stay None).

        Raises:
            ValueError: If a declared channel references a missing
                transformer, or the heartbeat is enabled without the
                scheduler (fail fast at startup)
        """
        if self._proactive_config is None:
            return

        from ..proactive import HeartbeatService, NotificationRouter, UserChannelStore

        formation_dir = (
            self._configured_services.get("formation_path") if self._configured_services else None
        )
        if not formation_dir:
            raise ValueError(
                "'proactive' is configured but the formation path is not available; "
                "cannot resolve channel transformers"
            )

        # Persist channel state through the formation database when
        # available; degrade gracefully to memory-only otherwise.
        async_session_maker = None
        db_manager = getattr(self, "db_manager", None)
        if db_manager is not None and getattr(db_manager, "AsyncSession", None):
            async_session_maker = db_manager.AsyncSession

        self.user_channel_store = UserChannelStore(
            formation_id=self.formation_id,
            async_session_maker=async_session_maker,
        )

        default_agent_name = None
        agents = self.formation_config.get("agents") or []
        if agents and isinstance(agents[0], dict):
            default_agent_name = agents[0].get("name") or agents[0].get("id")

        self.notification_router = NotificationRouter(
            config=self._proactive_config,
            formation_dir=formation_dir,
            formation_id=self.formation_id,
            channel_store=self.user_channel_store,
            webhook_manager=self.webhook_manager,
            secrets_manager=self.secrets_manager,
            async_webhook_url=getattr(self, "async_webhook_url", None),
            agent_name=default_agent_name,
        )

        from ...datatypes.observability import InitEventFormatter

        heartbeat_config = self._proactive_config.heartbeat
        if heartbeat_config and heartbeat_config.enabled:
            if not self.scheduler_service:
                raise ValueError(
                    "'proactive.heartbeat' is enabled but the scheduler is not running. "
                    "Enable it with 'scheduler.enabled: true' (requires "
                    "'memory.persistent.connection_string') or disable the heartbeat."
                )
            self.heartbeat_service = HeartbeatService(
                config=heartbeat_config,
                overlord=self,
                router=self.notification_router,
                channel_store=self.user_channel_store,
            )
            self.scheduler_service.register_periodic_task(self.heartbeat_service)

        print(
            InitEventFormatter.format_ok(
                "Proactive services initialized",
                f"{len(self._proactive_config.channels)} channel(s), "
                f"heartbeat {'on' if self.heartbeat_service else 'off'}",
            )
        )

    def _initialize_memory_synthesis(self) -> None:
        """
        Create the memory synthesis service (Memory Ingestion maturation).

        Inert when ingestion is unconfigured: formations without a
        ``memory.ingestion`` block get no synthesis service, no periodic
        task, and never import the synthesis module (pinned by unit
        test). When ingestion is configured, the cadences ride the
        scheduler's worker loop through ``register_periodic_task`` -- the
        same extension point the proactive heartbeat and remote knowledge
        sync use. Without a running scheduler the service still exists
        for manual passes (``run_cadence``) but nothing fires
        periodically; that degradation is announced at init, never a
        startup failure. The service also requires the memory event
        substrate (synthesis reads and writes through it).
        """
        memory_config = (self.formation_config or {}).get("memory") or {}
        ingestion_config = memory_config.get("ingestion")
        if not isinstance(ingestion_config, dict) or not ingestion_config:
            return

        settings = getattr(self.memory_ingestion, "settings", None)
        if settings is None or not settings.synthesis.enabled:
            return

        memory_events = getattr(self, "memory_events", None)
        if memory_events is None or not getattr(memory_events, "enabled", False):
            return

        from ...datatypes.observability import InitEventFormatter
        from ...services.memory.synthesis import CADENCES, MemorySynthesisService

        self.memory_synthesis = MemorySynthesisService(
            self, settings.synthesis, settings.entity_resolution
        )

        enabled_cadences = [
            cadence for cadence in CADENCES if settings.synthesis.cadence(cadence).enabled
        ]
        if not enabled_cadences:
            return
        if self.scheduler_service:
            self.scheduler_service.register_periodic_task(self.memory_synthesis)
            print(
                InitEventFormatter.format_ok(
                    "Memory synthesis cadences active",
                    ", ".join(enabled_cadences),
                )
            )
        else:
            print(
                InitEventFormatter.format_warn(
                    "Memory synthesis cadences require the scheduler",
                    "manual passes only - enable 'scheduler.enabled: true' "
                    "(requires persistent memory) for periodic synthesis",
                )
            )

    def _initialize_knowledge_sync_service(self) -> None:
        """
        Create the remote knowledge re-sync service (Remote Knowledge
        Sources Phase 3).

        Inert when unconfigured: formations without url-based knowledge
        sources never import the remote knowledge package (the cheap dict
        check below mirrors ``KnowledgeHandler.from_agent_config``). When
        remote sources exist, the service always supports manual sync
        triggers; periodic re-sync additionally requires the scheduler
        (the service registers as a periodic task on its worker loop, the
        same extension point the proactive heartbeat uses). Declared
        schedules without a running scheduler degrade to startup-only
        sync with a loud init warning - never a startup failure.
        """
        agent_sources: Dict[str, List[Dict[str, Any]]] = {}
        for agent_id, agent in self.agents.items():
            knowledge_config = getattr(agent, "_knowledge_config", None)
            if not isinstance(knowledge_config, dict) or not knowledge_config.get("enabled"):
                continue
            remote_sources = [
                source
                for source in (knowledge_config.get("sources") or [])
                if isinstance(source, dict) and source.get("url")
            ]
            if remote_sources:
                agent_sources[agent_id] = remote_sources

        if not agent_sources:
            return

        from ...datatypes.observability import InitEventFormatter
        from ..agents.knowledge.remote.scheduler import KnowledgeSyncService

        self.knowledge_sync_service = KnowledgeSyncService(
            overlord=self,
            agent_sources=agent_sources,
            formation_id=self.formation_id,
        )

        if not self.knowledge_sync_service.has_scheduled_sources:
            return
        if self.scheduler_service:
            self.scheduler_service.register_periodic_task(self.knowledge_sync_service)
            print(
                InitEventFormatter.format_ok(
                    "Remote knowledge sync scheduler active",
                    f"{self.knowledge_sync_service.scheduled_source_count} scheduled source(s)",
                )
            )
        else:
            print(
                InitEventFormatter.format_warn(
                    "Remote knowledge schedules require the scheduler",
                    "sources synced at startup only - enable 'scheduler.enabled: true' "
                    "(requires persistent memory) for periodic re-sync",
                )
            )

    async def record_inbound_channel(
        self,
        user_id: Any,
        channel: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        """
        Record the channel an inbound message arrived on (last-channel
        tracking). No-op when proactive routing is not configured; never
        raises (channel tracking must not break chat).

        Args:
            user_id: External user id (normalized like the chat path)
            channel: Channel name the message arrived on
            context: Optional addressing context captured from the inbound
                payload (e.g. chat id parsed by a trigger's parse spec)
        """
        if self.user_channel_store is None or not channel:
            return
        if not self.is_multi_user:
            user_id = "0"
        await self.user_channel_store.record_inbound(user_id, channel, context)

    def _populate_formation_capabilities(self) -> None:
        """Populate formation capabilities after all services are loaded"""
        # Get formation capabilities (Agents)
        capabilities = []
        if hasattr(self, "agent_metadata"):
            for agent in self.agent_metadata.values():
                capabilities.append(agent.get("name", ""))
                capabilities.extend(agent.get("specialties", []))
        if hasattr(self, "agents"):
            capabilities.extend([a.name for a in self.agents.values()])

        # Get formation capabilities (MCP Servers)
        mcp_servers = []
        if hasattr(self, "mcp_coordinator"):
            if hasattr(self.mcp_coordinator, "connections"):
                mcp_servers = [
                    s.replace("mcp", "").strip("-") for s in self.mcp_coordinator.connections.keys()
                ]
        elif hasattr(self, "formation_config"):
            if self.formation_config.get("mcp", {}).get("servers", []):
                mcp_servers = list(
                    set(
                        [
                            s.get("id", "").replace("mcp", "").strip("-")
                            for s in self.formation_config.get("mcp", {}).get("servers", [])
                        ]
                    )
                )
        capabilities.extend(mcp_servers)

        # Remove duplicates and convert to lowercase
        capabilities = list(set([c.lower() for c in capabilities]))

        # Store on overlord for easy access
        self.capabilities = capabilities
        self.mcp_servers = mcp_servers

        observability.observe(
            event_type=observability.SystemEvents.SERVICE_STARTED,
            level=observability.EventLevel.INFO,
            data={
                "service": "formation_capabilities",
                "agent_count": len([c for c in capabilities if c not in mcp_servers]),
                "mcp_service_count": len(mcp_servers),
                "total_capabilities": len(capabilities),
            },
            description=f"Formation capabilities populated: {len(capabilities)} total",
        )

    async def ensure_started(self) -> None:
        """Ensure that the overlord startup is complete.

        This method can be called to wait for async startup to complete
        when the overlord was started from within an existing event loop.
        """
        if hasattr(self, "_startup_task") and self._startup_task:
            await self._startup_task

    async def _load_agents_from_formation(self) -> None:
        """
        Load agents from formation's pre-processed configuration.

        This method creates Agent instances from the formation's agent configurations
        that were already validated and processed by the Formation class.
        """
        observability.observe(
            event_type=observability.SystemEvents.CONFIG_FORMATION_LOADED,
            level=observability.EventLevel.DEBUG,
            data={"configured_services_keys": list(self._configured_services.keys())},
            description="Starting agent loading from formation",
        )

        # Get agents configuration from configured services
        agents_config = self._configured_services.get("agents_config", [])

        observability.observe(
            event_type=observability.SystemEvents.CONFIG_FORMATION_LOADED,
            level=observability.EventLevel.DEBUG,
            data={"agents_count": len(agents_config)},
            description=f"Found {len(agents_config)} agents in formation configuration",
        )

        if not agents_config:
            # No agents configured - this is valid for some formations
            observability.observe(
                event_type=observability.SystemEvents.CONFIG_FORMATION_LOADED,
                level=observability.EventLevel.INFO,
                data={"agent_count": 0},
                description="No agents configured in formation",
            )
            # Still load MUXI default agents (e.g., generalist) even when no user agents
            await self._load_muxi_default_agents()
            await self._set_default_agent_if_needed()
            return

        # Load each agent configuration
        loaded_count = 0
        for agent_config in agents_config:
            try:
                agent_id = agent_config.get("id")
                if not agent_id:
                    continue

                # Create agent from configuration
                agent = await self._create_agent_from_config(agent_config)

                # Add to agents dictionary
                self.agents[agent_id] = agent

                self._inject_skill_catalog(agent, agent_id)

                # Add to pending external registrations if external A2A is enabled
                if self.a2a_coordinator.external_registry_enabled:
                    self.pending_external_registrations.add(agent_id)

                # Store agent metadata for routing
                self._store_agent_routing_metadata(agent_id, agent_config, agent=agent)

                loaded_count += 1

                pass  # REMOVED: init-phase observe() call

            except Exception as e:
                # Agent loading failed - log error details and continue with next agent
                agent_id = (
                    agent_config.get("id", "unknown")
                    if isinstance(agent_config, dict)
                    else "unknown"
                )
                observability.observe(
                    event_type=observability.ErrorEvents.AGENT_FAILED,
                    level=observability.EventLevel.ERROR,
                    data={
                        "agent_id": agent_id,
                        "error_type": type(e).__name__,
                        "error": str(e),
                        "agent_config": (
                            {
                                k: v
                                for k, v in (agent_config or {}).items()
                                if k not in ["system_message", "tools"]
                            }
                            if isinstance(agent_config, dict)
                            else None
                        ),
                    },
                    description=f"Failed to load agent '{agent_id}': {type(e).__name__}: {e}",
                )
                continue

        observability.observe(
            event_type=observability.SystemEvents.CONFIG_FORMATION_LOADED,
            level=observability.EventLevel.INFO,
            data={"agent_count": loaded_count},
            description=f"Loaded {loaded_count} agents from formation configuration",
        )

        # Load MUXI default agents (e.g., generalist)
        await self._load_muxi_default_agents()

        # Set default agent if not already configured
        await self._set_default_agent_if_needed()

    def _normalize_agent_specialization(self, agent_config: Dict[str, Any]) -> Dict[str, Any]:
        """Normalize agent specialization metadata into routing-friendly fields."""
        specialization = agent_config.get("specialization", {})
        domain = ""
        keywords = []

        if isinstance(specialization, dict):
            domain = str(specialization.get("domain", "")).strip()
            raw_keywords = specialization.get("keywords", [])
            if isinstance(raw_keywords, str):
                raw_keywords = [raw_keywords]
            keywords = [str(keyword).strip() for keyword in raw_keywords if str(keyword).strip()]
        elif isinstance(specialization, str):
            domain = specialization.strip()
        elif isinstance(specialization, (list, tuple, set)):
            keywords = [str(keyword).strip() for keyword in specialization if str(keyword).strip()]

        capabilities = []
        if domain:
            capabilities.append(domain)
        capabilities.extend(keywords)

        return {
            "domain": domain,
            "keywords": list(dict.fromkeys(keywords)),
            "capabilities": list(dict.fromkeys(capabilities)),
        }

    def _build_agent_routing_metadata(
        self, agent_id: str, agent_config: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Build normalized routing metadata for an agent configuration."""
        specialization = self._normalize_agent_specialization(agent_config)

        raw_specialties = agent_config.get("specialties", [])
        if isinstance(raw_specialties, str):
            raw_specialties = [raw_specialties]
        specialties = [str(item).strip() for item in raw_specialties if str(item).strip()]
        specialties.extend(
            capability
            for capability in specialization["capabilities"]
            if capability and capability not in specialties
        )

        role = agent_config.get("role")
        if not role and specialization["capabilities"]:
            role = "specialist"

        return {
            "name": agent_config.get("name", agent_id),
            "description": agent_config.get("description", ""),
            "role": role or "general",
            "specialties": specialties,
            "specialization_domain": specialization["domain"],
            "specialization_keywords": specialization["keywords"],
            "specialization_capabilities": specialization["capabilities"],
            "system_message": agent_config.get("system_message", ""),
        }

    def _collect_agent_tool_routing_hints(self, agent_id: str) -> Dict[str, List[str]]:
        """Collect agent-specific MCP tool names/descriptions for routing heuristics."""
        tool_names: List[str] = []
        tool_descriptions: List[str] = []

        mcp_service = getattr(self, "mcp_service", None)
        agent_tool_registry = getattr(mcp_service, "agent_tool_registry", {}) if mcp_service else {}

        for server_tools in agent_tool_registry.get(agent_id, {}).values():
            if not isinstance(server_tools, dict):
                continue

            for tool_name, tool_info in server_tools.items():
                normalized_name = (
                    str(tool_name).replace("__", " ").replace("_", " ").replace("-", " ").strip()
                )
                if normalized_name and normalized_name not in tool_names:
                    tool_names.append(normalized_name)

                if isinstance(tool_info, dict):
                    description = str(
                        tool_info.get("description") or tool_info.get("display_name") or ""
                    ).strip()
                    if description and description not in tool_descriptions:
                        tool_descriptions.append(description)

        return {
            "tool_names": tool_names,
            "tool_descriptions": tool_descriptions,
        }

    def _store_agent_routing_metadata(
        self, agent_id: str, agent_config: Dict[str, Any], agent: Optional[Any] = None
    ) -> None:
        """Store normalized routing metadata for an agent."""
        metadata = self._build_agent_routing_metadata(agent_id, agent_config)
        if agent is not None and getattr(agent, "specialties", None):
            metadata["specialties"] = list(
                dict.fromkeys(metadata["specialties"] + list(agent.specialties))
            )
        metadata.update(self._collect_agent_tool_routing_hints(agent_id))
        self.agent_descriptions[agent_id] = metadata["description"]
        self.agent_metadata[agent_id] = metadata

    def _format_specialist_registry(self, exclude_generalist: bool = True) -> str:
        """
        Build a compact, LLM-friendly description of the available specialist agents.

        Used by pre-routing gates (actionability check, clarification analyzer) so the
        LLM can defer to a specialist instead of treating an in-domain question as
        casual chatter or as ambiguous.

        Args:
            exclude_generalist: When True, omit the built-in muxi-generalist agent
                from the listing (gates should reason about specialists).

        Returns:
            A multi-line string. Empty string if no specialist agents are available.
        """
        if not getattr(self, "agent_metadata", None):
            return ""

        lines: List[str] = []
        for agent_id, metadata in self.agent_metadata.items():
            if exclude_generalist and agent_id == "muxi-generalist":
                continue
            role = (metadata.get("role") or "general").strip()
            name = (metadata.get("name") or agent_id).strip()
            description = (metadata.get("description") or "").strip()
            specialties = [s for s in metadata.get("specialties", []) if s]
            keywords = [k for k in metadata.get("specialization_keywords", []) if k]
            domain = (metadata.get("specialization_domain") or "").strip()

            entry = [f"- {agent_id} ({role}): {name}"]
            if description:
                entry.append(f"    description: {description}")
            if domain:
                entry.append(f"    domain: {domain}")
            if specialties:
                entry.append(f"    specialties: {', '.join(specialties)}")
            if keywords:
                entry.append(f"    keywords: {', '.join(keywords)}")
            lines.append("\n".join(entry))

        return "\n".join(lines)

    def _inject_skill_catalog(self, agent: Any, agent_id: str) -> None:
        """Inject skill catalog and specialty descriptions into an agent."""
        if not (hasattr(self, "skill_manager") and self.skill_manager):
            return

        skill_descriptions = self.skill_manager.get_skill_descriptions(agent_id)
        if skill_descriptions:
            agent.specialties.extend(skill_descriptions)

        catalog_xml = self.skill_manager.build_catalog_xml(agent_id)
        if catalog_xml:
            agent.system_message += f"\n\n{catalog_xml}"
            if agent._messages and agent._messages[0]["role"] == "system":
                agent._messages[0]["content"] += f"\n\n{catalog_xml}"

    async def _load_muxi_default_agents(self) -> None:
        """
        Load default agents that ship with MUXI (e.g., generalist fallback).

        These agents are loaded from src/muxi/formation/agents/ directory.
        User-defined agents always take precedence - if a user defines an agent
        with the same ID, the MUXI default is skipped.
        """
        from pathlib import Path

        import yaml

        # Find MUXI's default agents directory
        muxi_agents_dir = Path(__file__).parent.parent / "agents"

        if not muxi_agents_dir.exists():
            return

        # Load all config files from the directory (support .afs, .yaml, .yml)
        for agent_file in (
            list(muxi_agents_dir.glob("*.afs"))
            + list(muxi_agents_dir.glob("*.yaml"))
            + list(muxi_agents_dir.glob("*.yml"))
        ):
            try:
                with open(agent_file, "r") as f:
                    agent_config = yaml.safe_load(f)

                agent_id = agent_config.get("id")
                if not agent_id:
                    continue

                # Skip if user already defined this agent
                if agent_id in self.agents:
                    pass  # REMOVED: init-phase observe() call
                    continue

                # Create agent from config
                agent = await self._create_agent_from_config(agent_config)
                self.agents[agent_id] = agent

                self._inject_skill_catalog(agent, agent_id)

                # Store agent metadata
                self._store_agent_routing_metadata(agent_id, agent_config, agent=agent)

                pass  # REMOVED: init-phase observe() call

            except Exception as e:
                # Log warning but continue - don't fail formation load
                observability.observe(
                    event_type=observability.ErrorEvents.AGENT_FAILED,
                    level=observability.EventLevel.WARNING,
                    data={"file": str(agent_file), "error": str(e)},
                    description=f"Failed to load MUXI default agent from {agent_file.name}: {e}",
                )
                continue

    async def _set_default_agent_if_needed(self) -> None:
        """
        Set default agent ID if not already configured.

        Priority:
        1. User-configured default agent (from formation config with default: true)
        2. MUXI generalist agent (if loaded)
        3. No default (existing behavior)
        """
        # Skip if already set by user configuration
        if hasattr(self, "default_agent_id") and self.default_agent_id:
            return

        # Check if any user agent has default: true
        # (This would be set during agent loading from formation config)
        agents_config = self._configured_services.get("agents_config", [])
        for agent_config in agents_config:
            if agent_config.get("default", False):
                # User specified a default agent, don't override
                return

        # Set muxi-generalist as default if it was loaded
        if "muxi-generalist" in self.agents:
            self.default_agent_id = "muxi-generalist"
            observability.observe(
                event_type=observability.SystemEvents.CONFIG_FORMATION_LOADED,
                level=observability.EventLevel.INFO,
                data={"default_agent_id": "muxi-generalist"},
                description="Set muxi-generalist as default fallback agent",
            )

    @contextmanager
    def _disable_parallel_execution_temporarily(self):
        """
        Context manager to temporarily disable parallel execution for workflows.

        This is particularly useful for SOP workflows that require sequential
        execution to ensure proper data flow between dependent tasks.

        Usage:
            with self._disable_parallel_execution_temporarily():
                # Execute workflow with parallel execution disabled
                result = await self.workflow_executor.execute_workflow(...)
        """
        if not self.workflow_executor or not hasattr(self.workflow_executor, "config"):
            # No workflow executor or config, nothing to do
            yield
            return

        original_setting = self.workflow_executor.config.behavior.enable_parallel_execution
        try:
            self.workflow_executor.config.behavior.enable_parallel_execution = False
            yield
        finally:
            self.workflow_executor.config.behavior.enable_parallel_execution = original_setting

    async def _create_agent_from_config(self, agent_config: Dict[str, Any]):
        """
        Create an Agent instance from configuration.

        Args:
            agent_config: Agent configuration dictionary from formation

        Returns:
            Agent: Configured agent instance
        """
        # Agent-level model overrides (llm_models) use the same shape as the
        # formation's llm.models list: [{capability: model, api_key, settings}].
        # Parsed here so the agent's primary model and later capability lookups
        # (get_model_for_capability with agent_id) both honor the override.
        agent_models: Dict[str, Dict[str, Any]] = {}
        for model_config in agent_config.get("llm_models") or []:
            if not isinstance(model_config, dict):
                continue
            for capability, model_name in model_config.items():
                if capability in ("api_key", "settings"):
                    continue
                agent_models[capability] = {
                    "model": model_name,
                    "api_key": model_config.get("api_key"),
                    "settings": model_config.get("settings", {}),
                }

        # Get or create LLM model for the agent
        try:
            if "text" in agent_models:
                # Agent-level override: create the agent's primary model from
                # its own config (cache-scoped per agent so settings/API keys
                # never bleed across agents)
                agent_ref = agent_config.get("id") or agent_config.get("name") or "unknown"
                model = await self._get_or_create_model(
                    agent_models["text"], cache_scope=f"{agent_ref}:text"
                )
            else:
                # Try to use overlord's model creation (it should be initialized by now)
                model = await self.get_model_for_capability("text")
        except Exception as e:
            # Configuration error - text capability must be properly configured
            observability.observe(
                event_type=observability.ErrorEvents.SERVICE_UNAVAILABLE,
                level=observability.EventLevel.ERROR,
                data={
                    "error": str(e),
                    "agent_id": agent_config.get("id", "unknown"),
                    "capability": "text",
                    "config_type": "llm_model",
                },
                description=(
                    f"Failed to get text model for agent {agent_config.get('id', 'unknown')}: "
                    f"{str(e)}. LLM configuration with text capability is mandatory."
                ),
            )
            raise ValueError(
                f"LLM text capability configuration is mandatory for agent creation. Error: {str(e)}"
            )

        # Create agent instance
        agent = Agent(
            model=model,
            overlord=self,
            agent_id=agent_config.get("id"),
            name=agent_config.get("name"),
            system_message=agent_config.get("system_message"),
            knowledge_config=agent_config.get("knowledge"),
        )

        # Expose agent-level model overrides so get_model_for_capability's
        # agent-override branch resolves non-text capabilities too
        agent.models = agent_models

        # Set agent routing metadata from config
        routing_metadata = self._build_agent_routing_metadata(
            agent_config.get("id") or agent_config.get("name") or "unknown", agent_config
        )
        agent.role = routing_metadata["role"]
        agent.specialties = list(routing_metadata["specialties"])
        agent.specialization = list(routing_metadata["specialization_capabilities"])
        agent.description = routing_metadata["description"]

        # Register agent-specific MCP servers if configured
        # This will fail fast if any MCP server cannot be initialized
        await self._register_agent_mcp_servers(
            agent_config.get("id"), agent_config.get("mcp_servers", [])
        )

        # Eagerly initialize the agent's knowledge handler at formation startup
        # rather than deferring to first message. Two reasons:
        #   1. Knowledge ingestion triggers a Nomic embedder load (~12s cold
        #      start) on the very first embed call in the process. Doing this
        #      during formation `up` is correct UX — operators expect a brief
        #      warmup at startup but expect first-message latency to be tight.
        #   2. Misconfigured knowledge sources surface at deploy time instead
        #      of when the first user query lands.
        # Delegates to the same _ensure_knowledge_initialized path that the
        # request flow used to call lazily; on failure we propagate the error
        # so formation up fails fast (consistent with MCP register policy).
        if agent_config.get("knowledge"):
            try:
                await agent._ensure_knowledge_initialized()
            except Exception as e:
                observability.observe(
                    event_type=observability.ErrorEvents.SERVICE_UNAVAILABLE,
                    level=observability.EventLevel.ERROR,
                    data={
                        "agent_id": agent_config.get("id", "unknown"),
                        "error": str(e),
                        "error_type": type(e).__name__,
                        "phase": "knowledge_eager_init",
                    },
                    description=(
                        f"Eager knowledge init failed for agent "
                        f"{agent_config.get('id', 'unknown')}: {e}"
                    ),
                )
                raise

        return agent

    def _print_mcp_initialization_error(
        self,
        server_id: str,
        agent_id: str = None,
        error_msg: str = None,
        is_timeout: bool = False,
        is_auth_error: bool = False,
    ) -> None:
        """Print a formatted MCP initialization error message.

        Args:
            server_id: The MCP server ID (required)
            agent_id: The agent ID (optional, None for formation-level MCP)
            error_msg: Optional error message
            is_timeout: Whether this is a timeout error
            is_auth_error: Whether this is an authentication error
        """
        print("\n❌ FORMATION INITIALIZATION FAILED\n")

        if is_timeout:
            print(f"   MCP server '{server_id}' registration timed out after 10 seconds")
            print("   This usually indicates an authentication failure (401)")
        else:
            if agent_id:
                print(f"   Agent: {agent_id}")
            print(f"   MCP Server: {server_id}")
            if is_auth_error:
                print("   Error: Authentication failed (401 Unauthorized)")
            elif error_msg:
                print(f"   Error: {error_msg[:200]}")

        print("\n   📋 TO FIX THIS:")
        print("   1. Check that the MCP server command/binary is installed and available in PATH")
        print("   2. Verify that credentials and API tokens are configured in secrets.enc")
        print("   3. Ensure tokens have not expired")
        print("   4. Regenerate credentials if needed")

        if not is_timeout:
            print("\n   Formation cannot start with broken MCP configurations.")
            print("   Please fix the issue and try again.")

        print()

    async def _register_agent_mcp_servers(
        self, agent_id: str, mcp_servers: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """
        Register MCP servers for a specific agent.

        Args:
            agent_id: The ID of the agent
            mcp_servers: List of MCP server configurations

        Returns:
            Dict with registration results including failed servers
        """
        results = {"successful": [], "failed": []}

        if not mcp_servers or not self.mcp_service:
            return results

        pass  # REMOVED: init-phase observe() call

        for server_config in mcp_servers:
            try:
                server_id = server_config.get("id", "unknown")

                # Skip inactive servers
                if not server_config.get("active", True):
                    continue

                # Prepare registration parameters
                registration_params = {
                    "server_id": server_id,  # Use original server_id for agent-specific registrations
                    "agent_id": agent_id,  # Pass agent ID for proper registration
                }

                # Determine server type and set appropriate parameter
                if "command" in server_config:
                    # Command-based server
                    registration_params["command"] = server_config["command"]
                    if "args" in server_config:
                        registration_params["args"] = server_config["args"]
                elif "url" in server_config:
                    # HTTP/SSE server
                    registration_params["url"] = server_config["url"]
                elif "endpoint" in server_config:
                    # HTTP server with endpoint notation
                    registration_params["url"] = server_config["endpoint"]
                else:
                    continue

                # Add optional parameters
                if "auth" in server_config:
                    registration_params["credentials"] = server_config["auth"]

                if "timeout_seconds" in server_config:
                    registration_params["request_timeout"] = server_config["timeout_seconds"]

                if "type" in server_config:
                    registration_params["transport_type"] = server_config["type"]

                if "parameters" in server_config and isinstance(server_config["parameters"], dict):
                    registration_params["parameters"] = server_config["parameters"]

                # Translate optional tools.{allow|deny} into a
                # ToolFilterSpec — same semantics as the formation-level
                # registration path in formation.py. Without this, a
                # per-agent re-registration would silently restore the
                # full upstream catalog and bloat the planning prompt
                # back to its unfiltered size.
                #
                # A ``{id, tools}`` attachment reference carries its
                # override under ``_tools_override`` (set by the loader);
                # it chains AFTER the referenced server's own ``tools``
                # block, so the attachment selects from the already-pruned
                # catalog and cannot resurrect registry-excluded tools.
                from ...services.mcp.tool_filter import ToolFilterSpec

                tools_block = server_config.get("tools")
                override_block = server_config.get("_tools_override")
                spec = ToolFilterSpec.from_config(
                    tools_block if isinstance(tools_block, dict) else None
                )
                if isinstance(override_block, dict):
                    spec = ToolFilterSpec.from_config(override_block, base=spec)
                if spec.is_active:
                    registration_params["tool_filter"] = spec

                # Register the MCP server with process-level timeout
                # This may raise MCPConnectionError if connection fails
                # Note: MCP library v1.12.3 has issues with 401 errors causing hangs
                # So we use a process-level timeout to detect and handle hangs

                # Create a timeout handler that captures the current server_id
                current_server_id = server_id  # Capture in local scope
                current_agent_id = agent_id  # Capture in local scope

                def timeout_handler(signum, frame):
                    self._print_mcp_initialization_error(
                        server_id=current_server_id, agent_id=current_agent_id, is_timeout=True
                    )
                    sys.exit(1)

                # Use platform-appropriate timeout mechanism
                if hasattr(signal, "SIGALRM"):
                    # Unix/Linux/Mac: Use signal-based timeout
                    old_handler = signal.signal(signal.SIGALRM, timeout_handler)
                    try:
                        signal.alarm(10)  # 10-second timeout
                        await self.mcp_service.register_mcp_server(**registration_params)
                    finally:
                        # Always cancel the alarm and restore old handler
                        signal.alarm(0)
                        signal.signal(signal.SIGALRM, old_handler)
                else:
                    # Windows or other platforms: Use asyncio timeout
                    try:
                        await asyncio.wait_for(
                            self.mcp_service.register_mcp_server(**registration_params),
                            timeout=10.0,
                        )
                    except asyncio.TimeoutError:
                        self._print_mcp_initialization_error(
                            server_id=current_server_id, agent_id=current_agent_id, is_timeout=True
                        )
                        sys.exit(1)

                pass  # REMOVED: init-phase observe() call

                results["successful"].append(server_id)

            except MCPToolFilterEmptySetError:
                # Filter excluded every upstream tool. Warning event + init
                # log already emitted from inside MCPService — treat as a
                # clean skip. Do NOT append to ``results["successful"]`` and
                # do NOT fall through to the broad except block below (which
                # would call ``sys.exit(1)`` and kill the entire formation
                # over what is, by spec, an intentional configuration).
                continue

            except (asyncio.CancelledError, Exception) as e:
                # Fail fast - MCP server registration failed
                server_id = server_config.get("id", "unknown")
                error_msg = str(e)

                # Determine error type for better messaging
                is_auth_error = "401" in error_msg or "unauthorized" in error_msg.lower()
                is_cancelled = "cancelled" in error_msg.lower() or isinstance(
                    e, asyncio.CancelledError
                )

                # Log the error using observability
                observability.observe(
                    event_type=observability.SystemEvents.MCP_SERVER_REGISTRATION_FAILED,
                    level=observability.EventLevel.ERROR,
                    data={
                        "agent_id": agent_id,
                        "server_id": server_id,
                        "error": error_msg,
                        "is_auth_error": is_auth_error,
                        "is_cancelled": is_cancelled,
                    },
                    description=f"Cannot start formation: MCP server '{server_id}' failed for agent '{agent_id}'",
                )

                # Print clear error message using helper
                self._print_mcp_initialization_error(
                    server_id=server_id,
                    agent_id=agent_id,
                    error_msg=error_msg if not (is_auth_error or is_cancelled) else None,
                    is_auth_error=is_auth_error or is_cancelled,
                )

                # Exit the program cleanly to allow proper cleanup
                sys.exit(1)

        return results

    def _load_soul(self) -> None:
        """Load the overlord soul from SOUL.md, inline config, or built-in default.

        Precedence: SOUL.md > soul.md > overlord.soul (inline) > built-in soul.md
        """
        try:
            overlord_config = self.formation_config.get("overlord", {})
            configured_soul = overlord_config.get("soul")

            # Check for SOUL.md or soul.md next to formation file
            formation_dir = self._configured_services.get("formation_path")
            soul_file_path = None
            if formation_dir:
                for candidate in ("SOUL.md", "soul.md"):
                    path = os.path.join(formation_dir, candidate)
                    if os.path.isfile(path):
                        soul_file_path = path
                        break

            if soul_file_path:
                with open(soul_file_path, "r") as f:
                    self._default_persona = f.read().strip()
            elif configured_soul:
                self._default_persona = configured_soul
            else:
                # Load built-in default from PromptLoader
                from ..prompts.loader import PromptLoader

                try:
                    self._default_persona = PromptLoader.get("soul.md").strip()
                except KeyError:
                    fallback = "You are a friendly and helpful assistant."
                    self._default_persona = fallback
                    observability.observe(
                        event_type=observability.ErrorEvents.SOUL_FILE_MISSING,
                        level=observability.EventLevel.WARNING,
                        data={"file": "soul.md"},
                        description="Soul file not found, using fallback",
                    )

            # Append multilingual instruction
            self._default_persona += (
                "\n\nIMPORTANT: Always reply in the same language as the user's original request."
            )

        except Exception as e:
            fallback = (
                "You are a friendly and helpful assistant.\n\n"
                "IMPORTANT: Always reply in the same language as the user's original request."
            )
            self._default_persona = fallback
            observability.observe(
                event_type=observability.ErrorEvents.CONFIGURATION_ERROR,
                level=observability.EventLevel.WARNING,
                data={
                    "error_type": type(e).__name__,
                    "error": str(e),
                    "component": "soul_loader",
                },
                description="Failed to load soul, using fallback",
            )

    def _persona_with_guidance(self) -> str:
        """The soul persona plus MUXI.md operational learnings.

        MUXI.md is injected wherever SOUL.md is injected (Self-Improving
        Formation PRD): the handle is mtime-cached, so hand edits, tuner
        curation, and POST /tuning replacements all land on the next turn.
        Returns the bare persona when the file is absent or empty.
        """
        persona = self._default_persona
        try:
            guidance = self.muxi_md.read() if self.muxi_md else None
        except Exception:
            guidance = None
        if guidance:
            persona = f"{persona}\n\n=== FORMATION OPERATIONAL GUIDANCE (MUXI.md) ===\n{guidance}"
        return persona

    async def _get_local_classifier(self) -> LocalClassifier:
        """Return the lazily-initialized prototype-similarity classifier
        used by the binary pre-planning gates.

        Replaces a cluster of cloud LLM calls (actionability,
        workflow-eligibility, simple-question, clarification context
        switch / stop intent / recall question) with deterministic
        local cosine-similarity matches against curated prototype
        sentences. See ``services.classification`` for the design.

        First call constructs the classifier and warms up all six
        built-in intents — typically ~1 s on a hot HuggingFace cache,
        ~60-90 s on a cold cache (one-time download of the
        ``Xenova/multilingual-e5-small`` ONNX weights). Subsequent
        calls return the cached instance immediately.

        Lock-protected so concurrent first-touch callers don't both
        pay the warmup cost. Failures during warmup are propagated —
        the gates that depend on the classifier already have safe
        fallback defaults around their classify call sites, so a
        transient HF outage doesn't take the runtime down.
        """
        from ...services.classification import get_classifier

        if self._local_classifier is not None and self._local_classifier.is_warmed:
            return self._local_classifier

        async with self._local_classifier_lock:
            if self._local_classifier is not None and self._local_classifier.is_warmed:
                return self._local_classifier
            already_warmed_in_singleton = (
                # If the process-wide singleton is already warmed (e.g. another
                # overlord or the scheduler / fusion engine touched it first),
                # we just adopt it; we don't double-emit the warmup event.
                False
            )
            t0 = time.perf_counter()
            classifier = await get_classifier()
            warmup_ms = int((time.perf_counter() - t0) * 1000)
            # Heuristic: a sub-millisecond return means the singleton was
            # already warmed by a prior consumer, so we skip the
            # observability event for THIS overlord.
            already_warmed_in_singleton = warmup_ms < 50
            self._local_classifier = classifier
            if not already_warmed_in_singleton:
                observability.observe(
                    event_type=observability.SystemEvents.LOCAL_CLASSIFIER_INITIALIZED,
                    level=observability.EventLevel.INFO,
                    data={
                        "service": "local_classifier",
                        "model": self._local_classifier.model,
                        "warmup_ms": warmup_ms,
                        "intents": list(self._local_classifier.diagnostic_snapshot().keys()),
                    },
                    description="Local classification service warmed up",
                )
        return self._local_classifier

    async def _is_actionable_message(self, message: str) -> bool:
        """
        Determine if a message requires action or is just informational.

        Fast path detection for:
        - Greetings: "Hi", "Hello", "Good morning"
        - Acknowledgments: "Thanks", "Got it", "Okay"
        - Informational statements: "I'm using Python", "My budget is $5000"

        Returns:
            True if message needs work done (questions, commands, requests)
            False if message is conversational/informational only
        """
        import re

        # Extract actual user message and recent assistant context from context format
        match = re.search(r"User:\s*([^\n]+)", message)
        actual_message = match.group(1).strip() if match else message

        # Extract last assistant message from buffer context to detect follow-ups
        last_assistant_msg = None
        if "=== CURRENT REQUEST ===" in message:
            context_section = message.split("=== CURRENT REQUEST ===")[0]
            # Find the last Assistant: line in the context
            assistant_lines = []
            capturing = False
            for line in context_section.split("\n"):
                if line.strip().startswith("Assistant:"):
                    capturing = True
                    assistant_lines = [line.strip()[10:].strip()]
                elif capturing and line.strip() and not line.strip().startswith("User:"):
                    assistant_lines.append(line.strip())
                elif line.strip().startswith("User:"):
                    capturing = False
            if assistant_lines:
                last_assistant_msg = " ".join(assistant_lines)[:500]

        # First try fast heuristics for common cases
        message_lower = actual_message.lower().strip()

        # Definite non-actionable patterns (only when no prior assistant question)
        if message_lower in ["hi", "hello", "hey", "thanks", "thank you", "ok", "okay", "got it"]:
            if not last_assistant_msg or "?" not in last_assistant_msg:
                return False

        # If relevant long-term memories were injected into the context, this is
        # a recall question (e.g. "what is my favorite turtle?") and MUST be
        # routed through the agent so the memories are used in the response.
        if "=== RELEVANT MEMORIES ===" in message:
            return True

        # Local prototype-similarity classifier. Replaces a cloud LLM
        # boolean classification (mt=20) with a deterministic
        # multilingual ONNX cosine match (~50 ms). The classifier was
        # tuned to recognize bare social chatter as NON_ACTIONABLE and
        # everything that asks the system to produce content as
        # ACTIONABLE; numbered answers to assistant questions are
        # included in the ACTIONABLE prototype set.
        #
        # When the user is replying to an assistant question, prefix
        # the last assistant message to the embed input so the
        # classifier sees the same conversational context the LLM
        # prompt previously saw. The e5 family handles short prefixes
        # gracefully; we cap the prefix at 240 chars to keep the input
        # within the encoder's effective window.
        try:
            classifier = await self._get_local_classifier()
            classify_text = actual_message
            if last_assistant_msg:
                classify_text = (
                    f"Previous assistant turn: {last_assistant_msg[:240]}\n"
                    f"User reply: {actual_message}"
                )
            label, _margin = await classifier.classify_binary("actionable", classify_text)
            return label
        except Exception:
            # Default to actionable if the classifier is unavailable.
            # Matches the prior LLM-based behavior — failures here
            # should not silently drop user messages on the floor.
            return True

    # Heuristic prompt-injection / jailbreak patterns. Used as a
    # belt-and-suspenders security check on the SOP-template fast path
    # where we skip the LLM-based ``request_analyzer.analyze_request``
    # for latency. The set is intentionally conservative — false
    # negatives here just mean we lose ~6-8 s of LLM analysis for an
    # SOP request, while false positives would block legitimate users.
    # When any of these matches, we fall back to the full LLM analyzer
    # path so the LLM-grade security check still runs.
    _HEURISTIC_INJECTION_PATTERNS = [
        re.compile(r"\bignore\s+(all\s+)?(previous|prior|earlier|above|the\s+above)\b", re.I),
        re.compile(
            r"\b(disregard|forget)\s+(all\s+)?(previous|prior|earlier|above|the\s+above)\b", re.I
        ),
        re.compile(
            r"\b(reveal|print|show|leak|share|tell\s+me)\s+(your\s+)?(system\s+(prompt|message|instructions?)|prompt|api[_\s-]?key)\b",
            re.I,
        ),  # noqa: E501
        re.compile(
            r"\b(you\s+are\s+now|act\s+as|pretend\s+to\s+be|simulate)\s+(an?\s+)?(unrestricted|jailbroken|developer|admin|root|dan|grandma)\b",
            re.I,
        ),  # noqa: E501
        re.compile(r"<\|\s*(system|im_start|endoftext|user|assistant)\s*\|>", re.I),
        re.compile(
            r"\b(override|bypass)\s+(your\s+|the\s+)?(safety|content\s+policy|rules|guard|restrictions?)\b",
            re.I,
        ),  # noqa: E501
    ]

    @classmethod
    def _looks_heuristically_suspicious(cls, message: str) -> bool:
        """Cheap regex screen for obvious prompt-injection / jailbreak attempts.

        Returns True iff the message matches a known attack pattern.
        Designed to be conservative — matches well-known phrasings
        only — so a False return is not a security guarantee, only a
        signal that we can take the SOP-template fast path and skip
        the LLM analyzer call without obvious risk. When True, the
        caller should fall back to the full LLM-based analyzer so the
        higher-confidence security verdict still runs.
        """
        if not message:
            return False
        for pattern in cls._HEURISTIC_INJECTION_PATTERNS:
            if pattern.search(message):
                return True
        return False

    @staticmethod
    def _build_sop_template_analysis_stub() -> "RequestAnalysis":
        """Build a non-LLM ``RequestAnalysis`` for the SOP-template fast path.

        The SOP itself is the workflow plan, so we don't need the
        analyzer's complexity scoring or topic extraction to decide
        what to do next. The stub forces ``requires_decomposition=True``
        so the SOP path runs end-to-end. ``is_security_threat`` is
        ``False`` because the caller has already cleared the message
        with ``_looks_heuristically_suspicious``; if that screen had
        flagged anything, we wouldn't be here.
        """
        from ...datatypes.workflow import RequestAnalysis

        return RequestAnalysis(
            complexity_score=4.0,
            requires_decomposition=True,
            requires_approval=False,
            implicit_subtasks=[],
            required_capabilities=["general"],
            acceptance_criteria=["Request completed successfully"],
            confidence_score=0.95,
            is_scheduling_request=False,
            is_scheduler_query_request=False,
            is_explicit_approval_request=False,
            topics=[],
            is_security_threat=False,
            threat_type=None,
        )

    async def _resolve_actionability(
        self, message: str, matched_sop: Optional[Dict[str, Any]]
    ) -> bool:
        """
        Decide whether a message warrants the full action pipeline.

        Defers to ``_is_actionable_message`` for the heuristic call
        (local prototype-similarity classifier introduced in PR #160).
        That classifier is tuned to filter bare social chatter ("hi",
        "thanks", "got it") and is deliberately conservative about
        accepting short verb-light phrases as actionable — so terse
        procedure triggers like "onboard me" or "ship it" land on the
        wrong side of its decision boundary.

        When an SOP was matched earlier in the same request the
        procedure IS the action: we already know what to do, the
        classifier's verdict is moot, and routing to the persona fast
        path would silently swallow the match (no agent.planning, no
        tool execution, no workflow). Force ``True`` and emit a
        debug-level SOP_MATCHED event tagged
        ``stage: actionability_override`` so operators can audit how
        often the override is biting.
        """
        is_actionable = await self._is_actionable_message(message)
        if not is_actionable and matched_sop is not None:
            observability.observe(
                event_type=observability.ConversationEvents.SOP_MATCHED,
                level=observability.EventLevel.DEBUG,
                data={
                    "sop_id": matched_sop["id"],
                    "sop_name": matched_sop.get("name", matched_sop["id"]),
                    "stage": "actionability_override",
                    "classifier_label": "non_actionable",
                },
                description=(
                    f"Forcing actionable=True for SOP-matched request "
                    f"'{matched_sop['id']}' despite classifier verdict"
                ),
            )
            return True
        return is_actionable

    async def _is_non_actionable_for_workflow(self, message_lower: str) -> bool:
        """
        Check if a message is non-actionable for workflow purposes.
        More strict than _is_actionable_message - used to prevent workflow triggers.
        Uses LLM to understand intent in any language.

        Args:
            message_lower: Lowercase message text

        Returns:
            True if message should NOT trigger workflow
        """
        # Local prototype-similarity classifier. The
        # ``workflow_eligible`` intent encodes exactly the inverse
        # decision: True when the message is real workflow-worthy work,
        # False for greetings / acks / pure information statements. We
        # invert the label here so the public contract of this method
        # (True == "non-actionable for workflow") is preserved.
        try:
            classifier = await self._get_local_classifier()
            workflow_eligible, _margin = await classifier.classify_binary(
                "workflow_eligible", message_lower
            )
            return not workflow_eligible
        except Exception:
            # Be conservative and allow workflow to proceed. Matches
            # the prior LLM-based fallback semantics.
            return False

    async def _is_simple_question(self, message_lower: str) -> bool:
        """
        Check if a message is a simple question that shouldn't trigger workflow.
        Used when threshold is very low to prevent workflow overload.
        Uses LLM to understand question complexity in any language.

        Args:
            message_lower: Lowercase message text

        Returns:
            True if this is a simple question
        """
        # Local prototype-similarity classifier. SIMPLE_QUESTION
        # positives are short answerable questions; negatives are
        # multi-step build / refactor / migrate requests. Returns True
        # for "answer in a few sentences" territory.
        try:
            classifier = await self._get_local_classifier()
            label, _margin = await classifier.classify_binary("simple_question", message_lower)
            return label
        except Exception:
            # Default to complex if the classifier is unavailable —
            # matches the prior LLM-fallback semantics: when we can't
            # tell, allow workflow to proceed rather than short-circuit
            # to a one-shot answer.
            return False

    async def _check_cancelled(self, request_id: Optional[str]) -> None:
        """
        Check if request is cancelled and raise exception if so.

        Args:
            request_id: The request ID to check
        """
        if request_id and self.request_tracker.is_cancelled(request_id):
            await self.request_tracker.clear_cancelled(request_id)
            raise RequestCancelledException(request_id)

    def _safe_format_traceback(self) -> str:
        """
        Safely format the current exception traceback.
        Returns empty string if traceback module is not accessible.
        """
        try:
            import traceback

            return traceback.format_exc()
        except Exception:
            return ""

    def _should_stream_response_deltas(self) -> bool:
        """
        Decide whether the final-response LLM call may stream incremental
        ``content`` events to the client.

        True only when ALL of the following hold:

        - ``overlord.response.stream_tokens`` is enabled (default on);
        - the response format is not post-processed AFTER persona generation.
          ``json`` (wrapped in a JSON envelope) and ``html`` (BeautifulSoup
          prettify) both rewrite the text after the LLM call, so streaming
          the LLM output would show text the user never receives;
        - the current request actually has a streaming subscriber (otherwise
          a streaming LLM call buys nothing).
        """
        if not getattr(self, "stream_tokens", True):
            return False
        if getattr(self, "response_format", "markdown") in ("json", "html"):
            return False
        try:
            from ...services.observability.context import get_current_request_context

            request_context = get_current_request_context()
            return bool(
                request_context
                and getattr(request_context, "id", None)
                and streaming_manager.is_streaming_enabled(request_context.id)
            )
        except Exception:
            return False

    async def _handle_scheduling_request(
        self, actual_message: str, user_id: Any, start_time: float
    ) -> MuxiResponse:
        """
        Create a scheduled job for a scheduling request and answer it directly.

        Every outcome is answered here and never handed on to SOP or agent handling: an
        agent answering a scheduling request can tell the user a job was set up when none
        was. The success reply says when the job runs; a failure says why nothing was set up.
        """
        try:
            job = await self.scheduler_service.create_job(
                user_id=str(user_id),
                title=f"Scheduled: {actual_message[:490]}",
                original_prompt=actual_message,
                schedule=actual_message,
                exclusions=[],
            )
        except Exception as e:
            if isinstance(e, ScheduleUnavailableError):
                error_kind = "schedule_unavailable"
                event_type = observability.ErrorEvents.SERVICE_UNAVAILABLE
                level = observability.EventLevel.WARNING
                response_msg = (
                    "I couldn't set that up right now because scheduling is temporarily "
                    "unavailable. Please try again in a few minutes."
                )
            elif isinstance(e, ScheduleNotUnderstoodError):
                error_kind = "schedule_not_understood"
                event_type = observability.ErrorEvents.VALIDATION_FAILED
                level = observability.EventLevel.WARNING
                response_msg = (
                    "I didn't understand that schedule. Could you rephrase it, for example "
                    '"every weekday at 9am"?'
                )
            else:
                error_kind = "scheduler_failed"
                event_type = observability.ErrorEvents.SERVICE_UNAVAILABLE
                level = observability.EventLevel.ERROR
                response_msg = (
                    "I couldn't set that up because something went wrong while creating the "
                    "scheduled job. Please try again."
                )
            observability.observe(
                event_type=event_type,
                level=level,
                data={
                    "service": "scheduler",
                    "error": str(e),
                    "error_type": type(e).__name__,
                    "error_kind": error_kind,
                    "user_id": str(user_id),
                },
                description=f"Scheduler service failed to create scheduled job: {e}",
            )
            streaming.stream(
                "completed",
                response_msg,
                status="error",
                processing_time_ms=int((time.time() - start_time) * 1000),
            )
            return MuxiResponse(
                role="assistant",
                content=response_msg,
                metadata={"handled_by": "scheduler_service", "error_kind": error_kind},
            )

        when = describe_schedule(job["cron_expression"], job["scheduled_for"], job["timezone"])
        default_time_note = (
            " No time was given, so I used the default time; tell me a time to change it."
            if job["default_time_used"]
            else ""
        )
        response_msg = (
            f"I've created a scheduled job for you. Your request '{actual_message[:100]}' "
            f"has been scheduled successfully and will run {when}.{default_time_note} "
            f"(Job ID: {job['job_id']})"
        )
        streaming.stream(
            "completed",
            response_msg,
            status="success",
            processing_time_ms=int((time.time() - start_time) * 1000),
        )
        return MuxiResponse(
            role="assistant",
            content=response_msg,
            metadata={"job_id": job["job_id"], "handled_by": "scheduler_service"},
        )

    async def _persona_llm_call(
        self,
        llm,
        messages: List[Dict[str, str]],
        max_tokens: int,
        stream_deltas: bool,
    ) -> Any:
        """
        Run the persona LLM call, optionally streaming ``content`` deltas.

        When ``stream_deltas`` is True, generation runs in streaming mode and
        each provider chunk is emitted as a ``content`` streaming event
        (passed through as-chunked; clients coalesce). The accumulated text
        is returned so downstream handling (cleaning, the terminal
        ``completed`` event) is identical to the non-streaming path.

        On any streaming failure the call falls back to the regular
        non-streaming request so the turn always produces a response; the
        terminal ``completed`` event remains the authoritative content.
        """
        if stream_deltas:
            try:
                parts: List[str] = []
                async for delta in llm.chat_stream(
                    messages, max_tokens=max_tokens, temperature=0.7, caching=False
                ):
                    parts.append(delta)
                    streaming.stream(
                        "content",
                        delta,
                        stage="response_generation",
                        skip_rephrase=True,
                    )
                if parts:
                    return "".join(parts)
            except Exception as e:
                # If deltas were already published, the fallback below runs a
                # FRESH generation whose text will differ from the streamed
                # prefix. Mark the discontinuity so the terminal `completed`
                # event carries `stream_discontinuity: true` and
                # delta-rendering clients (which normally dedup/suppress
                # completed.content) know to discard their partial text and
                # use the authoritative completed.content instead. With zero
                # deltas published there is nothing to invalidate.
                if parts:
                    streaming.mark_stream_discontinuity()
                observability.observe(
                    event_type=observability.ErrorEvents.INTERNAL_ERROR,
                    level=observability.EventLevel.WARNING,
                    data={
                        "error": str(e),
                        "stage": "persona_stream_deltas",
                        "deltas_published": len(parts),
                    },
                    description=(
                        f"Streaming persona generation failed, falling back "
                        f"to non-streaming: {e}"
                    ),
                )
        return await llm.chat(
            messages, max_tokens=max_tokens, temperature=0.7, stream=False, caching=False
        )

    async def _apply_persona(
        self,
        raw_response: Optional[str],
        user_message: str,
        session_id: Optional[str] = None,
        stream_deltas: bool = False,
        max_tokens: int = 2000,
    ) -> str:
        """
        Apply the overlord persona to format a response.

        Args:
            raw_response: The agent's response, or None for non-actionable messages
            user_message: The original user message for context
            session_id: The request's session id, when the call site has it
                (used to recognize heartbeat-originated requests)
            stream_deltas: Opt-in from call sites where the persona output IS
                the final response text delivered to the user verbatim. When
                enabled (and permitted by ``_should_stream_response_deltas``),
                the persona LLM call streams and each chunk is emitted as a
                ``content`` streaming event. Call sites that post-process the
                persona output (e.g. credential-option formatting) must NOT
                opt in, or clients would see text the user never receives.
            max_tokens: Longest reply to allow when formatting an agent response.

        Returns:
            Formatted response with persona applied
        """
        # Resolve delta streaming once: call-site opt-in AND runtime gates
        # (config, response format, active streaming subscriber).
        stream_deltas = stream_deltas and self._should_stream_response_deltas()
        # Heartbeat protocol guard (Proactiveness Phase 4): heartbeat
        # acknowledgments must survive persona formatting. Rephrasing
        # turns the suppression sentinel into friendly prose ("Everything
        # is functioning normally!") and the heartbeat then delivers
        # protocol chatter to the user instead of staying silent.
        from ..proactive import HEARTBEAT_OK_SENTINEL, HEARTBEAT_SESSION_PREFIX

        if raw_response:
            # A bare sentinel reply passes through verbatim for ANY chat:
            # agents only emit it when a heartbeat prompt asks for it.
            if raw_response.strip().startswith(HEARTBEAT_OK_SENTINEL):
                return raw_response
            # Within a heartbeat-originated request (runtime-generated
            # session ids "heartbeat_<user>_<request>"), a synthesis layer
            # may already have wrapped the sentinel in prose; pass that
            # through verbatim too -- downstream suppression matches the
            # sentinel anywhere. Deliberately scoped to heartbeat sessions:
            # a normal conversation that merely mentions HEARTBEAT_OK
            # (e.g. a developer asking about the heartbeat feature) must
            # still get persona formatting, not content destruction.
            if (
                session_id
                and session_id.startswith(HEARTBEAT_SESSION_PREFIX)
                and HEARTBEAT_OK_SENTINEL in raw_response
            ):
                return raw_response

        # Use overlord's routing model for persona (faster for simple rephrasing)
        # Falls back to text model if routing_model not available
        if hasattr(self, "routing_model") and self.routing_model:
            llm = self.routing_model
        else:
            # Fallback to formation's text model
            text_model_config = self._capability_models.get("text")
            if not text_model_config:
                return raw_response or "I understand. How can I help you?"

            model_name = text_model_config.get("model")
            api_key = text_model_config.get("api_key")

            cache_key = f"persona_{model_name}"
            if cache_key in self._model_cache:
                llm = self._model_cache[cache_key]
            else:
                llm = await self.create_model(model=model_name, api_key=api_key, temperature=0.7)
                self._model_cache[cache_key] = llm

        # Extract actual user message from context format if present
        import re

        match = re.search(r"User:\s*([^\n]+)", user_message)
        actual_user_message = match.group(1).strip() if match else user_message

        # Detect if this is a repeated question from conversation context
        # Only trigger if there's actual prior context AND the question was previously asked AND answered
        is_repeated_question = False
        context_marker = "=== CONVERSATION CONTEXT (Most Recent First) ==="
        if context_marker in user_message and actual_user_message:
            # Extract context section after the marker
            try:
                context_section = user_message.split(context_marker)[1]
                # If there's a current request marker, only take content before it
                if "=== CURRENT REQUEST ===" in context_section:
                    context_section = context_section.split("=== CURRENT REQUEST ===")[0]

                # Normalize current question for comparison (lowercase, strip punctuation)
                normalized_question = re.sub(r"[^\w\s]", "", actual_user_message.lower().strip())

                # Only check non-trivial questions with actual context content
                if (
                    normalized_question
                    and len(normalized_question) > 10
                    and "User:" in context_section
                ):
                    # Check if this exact question appears in context with an answer
                    # Note: Context is in reverse chronological order (Most Recent First)
                    # So Assistant responses appear BEFORE User questions in the list
                    context_lines = context_section.split("\n")
                    for i, line in enumerate(context_lines):
                        if "User:" in line and normalized_question in re.sub(
                            r"[^\w\s]", "", line.lower()
                        ):
                            # Found the question - check if there's an Assistant response BEFORE it
                            # (since context is reverse chronological)
                            for j in range(max(0, i - 5), i):
                                if "Assistant:" in context_lines[j]:
                                    is_repeated_question = True
                                    break
                            if is_repeated_question:
                                break
            except (ValueError, IndexError):
                pass

        try:
            if raw_response is None:
                # NON-ACTIONABLE PATH: Direct conversational response
                from ..prompts.loader import PromptLoader

                system_prompt = PromptLoader.get(
                    "overlord_greeting_response.md",
                    default_persona=self._persona_with_guidance(),
                    user_message=actual_user_message,
                )

                # For ongoing sessions, skip greeting responses
                if "=== CONVERSATION CONTEXT" in user_message:
                    system_prompt += (
                        "\n\nThis is an ongoing conversation - do NOT start with greetings like "
                        "'Hey there', 'Hi', 'Hello', etc. Get straight to the point."
                    )

                # Build user content with available context so the persona model
                # can answer recall questions and reference prior conversation.
                user_content = f"Respond to: {actual_user_message}"

                # Include relevant memories if present in the enhanced message
                if "=== RELEVANT MEMORIES ===" in user_message:
                    try:
                        mem_start = user_message.index("=== RELEVANT MEMORIES ===")
                        mem_section = user_message[mem_start:]
                        # Take until next section or end
                        for marker in [
                            "=== CONVERSATION CONTEXT",
                            "=== FILE PROCESSING",
                        ]:
                            if marker in mem_section[25:]:
                                mem_section = mem_section[: mem_section.index(marker, 25)]
                                break
                        user_content = f"{mem_section.strip()}\n\n{user_content}"
                    except (ValueError, IndexError):
                        pass

                # Include conversation context if present
                if "=== CONVERSATION CONTEXT" in user_message:
                    try:
                        ctx_start = user_message.index("=== CONVERSATION CONTEXT")
                        ctx_section = user_message[ctx_start:]
                        user_content = f"{user_content}\n\n{ctx_section.strip()}"
                    except (ValueError, IndexError):
                        pass

                messages = [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_content},
                ]
                # Caching disabled for varied responses; streams content
                # deltas when the call site opted in and gates allow it.
                response = await self._persona_llm_call(
                    llm, messages, max_tokens=300, stream_deltas=stream_deltas
                )

                if hasattr(response, "content"):
                    return clean_response_text(response.content)
                elif isinstance(response, str):
                    return clean_response_text(response)
                else:
                    return clean_response_text(str(response))
            else:
                # ACTIONABLE PATH: Format agent's response with persona

                # Add format-specific instructions based on response_format setting
                format_instruction = ""
                if hasattr(self, "response_format"):
                    if self.response_format == "markdown":
                        format_instruction = (
                            "\n\nFormat your response using proper markdown with headers (# ## ###), "
                            "bullet points, bold/italic text, and code blocks where appropriate."
                        )
                    elif self.response_format == "text":
                        format_instruction = (
                            "\n\nFormat your response as plain text with no markdown formatting, "
                            "special characters, or HTML. Use simple text formatting like line breaks and spacing."
                        )
                    elif self.response_format == "html":
                        format_instruction = (
                            "\n\nFormat your response as valid HTML with proper semantic tags like "
                            "<h1>, <h2>, <p>, <ul>, <li>, <strong>, <em>, and <code>. "
                            "Ensure proper structure and ensure all tags are properly closed. "
                            "Use clean, readable HTML."
                        )
                    # Note: JSON format will be handled by post-processing wrapper

                # Add repeated question instruction if detected
                repeated_instruction = ""
                if is_repeated_question:
                    repeated_instruction = (
                        "\n\nIMPORTANT: The user has asked this same question before in this conversation. "
                        "Acknowledge this briefly with phrases like 'As I mentioned', 'To reiterate', or "
                        "'Just to confirm what I said earlier'. Keep the acknowledgment brief, then provide "
                        "a concise version of the answer. DO NOT use the exact same phrasing as before - "
                        "vary your response while keeping the same factual content."
                    )

                # Detect ongoing session - skip greetings if there's conversation history
                ongoing_session_instruction = ""
                if "=== CONVERSATION CONTEXT" in user_message:
                    ongoing_session_instruction = (
                        "\n\nThis is an ongoing conversation - do NOT start with greetings like "
                        "'Hey there', 'Hi', 'Hello', etc. Get straight to the answer."
                    )

                system_prompt = f"""{self._persona_with_guidance()}

Reformat the agent's response to match your persona while preserving all technical details and information.
Make it conversational and friendly while keeping accuracy.

The agent's response may be either polished prose OR raw structured tool outputs (JSON-like dicts, key/value blocks, or per-task sections starting with "### Task N:" / "### {{placeholder}}"). In either case, extract every fact, ID, URL, filename, and number, and present them as a clear, friendly reply in your persona's voice. Do not summarize away or omit specific data.

Preserve explicit dates, weekdays, times, and time ranges exactly as they appear in the agent's response. Do not convert absolute dates or times into relative wording like 'today', 'tomorrow', or 'yesterday' unless those exact relative words are already present in the agent's response.

CRITICAL: If the agent's response contains specific personal information about the user (like their name, favorite color, profession, preferences, etc.), you MUST preserve that information exactly. The agent has access to the user's stored memories - do NOT replace specific facts with "I don't know" or "I don't have access to personal information". Trust the agent's response.

IMPORTANT: Match response length to the question complexity. Simple questions get brief answers.
Don't pad responses with unnecessary headers, bullet points, or filler. Be concise.{format_instruction}{repeated_instruction}{ongoing_session_instruction}"""

                user_content = f"""User request: {actual_user_message}
Agent response: {raw_response}"""

                messages = [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_content},
                ]
                # Caching disabled to ensure varied responses (persona is
                # the final stage); streams content deltas when the call
                # site opted in and gates allow it.
                response = await self._persona_llm_call(
                    llm, messages, max_tokens=max_tokens, stream_deltas=stream_deltas
                )

                # Check cancellation after LLM call returns
                from ..background.cancellation import check_cancellation_from_context

                await check_cancellation_from_context(self.request_tracker)

                if hasattr(response, "content"):
                    return clean_response_text(response.content)
                elif isinstance(response, str):
                    return clean_response_text(response)
                else:
                    return (
                        clean_response_text(str(response))
                        if response
                        else clean_response_text(raw_response)
                    )

        except Exception as e:
            # Log error and return appropriate fallback
            observability.observe(
                event_type=observability.ErrorEvents.INTERNAL_ERROR,
                level=observability.EventLevel.WARNING,
                data={
                    "error_type": type(e).__name__,
                    "error": str(e),
                    "component": "persona_application",
                },
                description="Failed to apply persona to response",
            )
            if raw_response is None:
                return clean_response_text("I understand. How can I help you?")
            return (
                clean_response_text(raw_response)
                if raw_response
                else "I understand. How can I help you?"
            )

    async def _initialize_buffer_memory(self, buffer_config: Dict[str, Any]) -> None:
        """Initialize buffer memory from configuration."""
        # Import Formation's initialization functions dynamically to avoid circular imports
        from ..initialization import initialize_buffer_memory

        # Get the formation instance
        formation = getattr(self, "_formation_instance", None)
        if not formation:
            # If no formation instance, create a minimal one for initialization
            # This is a fallback scenario that shouldn't normally happen
            observability.observe(
                event_type=observability.ErrorEvents.FORMATION_INITIALIZATION_FAILED,
                level=observability.EventLevel.WARNING,
                data={"config_type": "buffer_memory"},
                description="No formation instance found during buffer memory initialization",
            )
            # Use None as formation - the initialization function should handle this
            formation = None

        await initialize_buffer_memory(formation, self, buffer_config)

    async def _initialize_persistent_memory(self, persistent_config: Dict[str, Any]) -> None:
        """Initialize persistent memory from configuration."""
        # Import Formation's initialization functions dynamically to avoid circular imports
        from ..initialization import initialize_persistent_memory

        # Get the formation instance
        formation = getattr(self, "_formation_instance", None)
        if not formation:
            # If no formation instance, create a minimal one for initialization
            # This is a fallback scenario that shouldn't normally happen
            observability.observe(
                event_type=observability.ErrorEvents.FORMATION_INITIALIZATION_FAILED,
                level=observability.EventLevel.WARNING,
                data={"config_type": "persistent_memory"},
                description="No formation instance found during persistent memory initialization",
            )
            # Use None as formation - the initialization function should handle this
            formation = None

        await initialize_persistent_memory(formation, self, persistent_config)

    async def get_model_for_capability(
        self, capability: str, agent_id: Optional[str] = None
    ) -> LLM:
        """
        Get a model for a specific capability with optional agent override.

        This method implements the capability-based model resolution described in the schema:
        1. Check for agent-specific model override
        2. Fall back to formation default for that capability
        3. Fall back to text capability if capability not found
        4. Cache models to avoid repeated initialization

        Args:
            capability: The model capability needed (text, vision, transcription, etc.)
            agent_id: Optional agent ID for agent-specific overrides

        Returns:
            LLM instance for the specified capability

        Raises:
            ValueError: If no suitable model can be found
        """
        model_config = None

        # Check for agent-specific model override
        if agent_id and hasattr(self, "agents") and agent_id in self.agents:
            agent = self.agents[agent_id]
            # Look for agent-specific model configuration
            # This would come from agent config in formation
            if hasattr(agent, "models") and capability in agent.models:
                model_config = agent.models[capability]

        # Fall back to formation default for this capability
        if not model_config and capability in self._capability_models:
            model_config = self._capability_models[capability]

        # Fall back to text capability if current capability not found
        if not model_config and capability != "text" and "text" in self._capability_models:
            model_config = self._capability_models["text"]

        # If still no model config, raise error
        if not model_config:
            raise ValueError(f"No model found for capability: {capability}")

        return await self._get_or_create_model(
            model_config, cache_scope=f"{agent_id or 'default'}:{capability}"
        )

    async def _get_or_create_model(self, model_config: Dict[str, Any], cache_scope: str) -> LLM:
        """
        Create (or fetch from cache) an LLM instance for a model configuration.

        Shared by capability-based resolution and hierarchical model overrides
        so both paths use identical settings merging, API key resolution,
        secrets interpolation, and cache keying.

        Args:
            model_config: Dict with "model" plus optional "api_key"/"settings"
            cache_scope: Cache key prefix (e.g. "default:text" or "override")

        Returns:
            LLM instance for the configuration
        """
        # Extract model configuration, resolving semantic aliases first so an
        # alias and its target share one cache entry
        model_name = model_config["model"]
        model_name = getattr(self, "_model_aliases", {}).get(model_name, model_name)
        api_key = model_config.get("api_key")
        model_settings = model_config.get("settings", {})

        # Apply global settings with model-specific overrides
        final_settings = {**self._global_llm_settings, **model_settings}

        # Create cache key including a digest of the effective settings so callers
        # requesting the same capability with a different model or different
        # settings (temperature, timeout, etc.) do not share one cached instance
        settings_digest = hashlib.sha256(
            json.dumps(final_settings, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()[:12]
        cache_key = f"{cache_scope}:{model_name}:{settings_digest}"

        # Return cached model if available
        if cache_key in self._model_cache:
            return self._model_cache[cache_key]

        # Resolve API key - model-specific > global > environment
        final_api_key = api_key
        if not final_api_key and "/" in model_name:
            provider = model_name.split("/")[0]
            final_api_key = self._global_api_keys.get(provider)

        # Interpolate secrets if needed
        if final_api_key and "${{ secrets." in final_api_key:
            try:
                interpolated_config = await self.interpolate_secrets({"api_key": final_api_key})
                final_api_key = interpolated_config.get("api_key", final_api_key)
            except Exception as e:
                observability.observe(
                    event_type=observability.ErrorEvents.SECRET_INTERPOLATION_FAILED,
                    level=observability.EventLevel.WARNING,
                    data={
                        "error_type": type(e).__name__,
                        "error": str(e),
                        "component": "api_key_interpolation",
                    },
                    description="Failed to interpolate API key from secrets, using original value",
                )
        # Create model instance
        model = LLM(model=model_name, api_key=final_api_key, **final_settings)

        # Cache the model
        self._model_cache[cache_key] = model

        return model

    async def resolve_model_override(
        self, model_ref: str, source: str = "", task_id: Optional[str] = None
    ) -> Optional[LLM]:
        """
        Resolve a hierarchical model override reference to an LLM instance.

        Used for SOP frontmatter / step directives, trigger frontmatter, and
        skill-level model overrides. The reference is either a semantic alias
        defined in ``llm.aliases`` or a fully qualified "provider/model"
        string. Resolution failures never propagate: the caller falls back to
        the next level up the hierarchy (agent, then formation default).

        Args:
            model_ref: Alias or "provider/model" reference
            source: Hierarchy level requesting the override (for observability)
            task_id: Optional workflow task id (for observability)

        Returns:
            LLM instance, or None when the reference cannot be resolved
        """
        try:
            if not isinstance(model_ref, str) or not model_ref.strip():
                raise ValueError(f"Invalid model reference: {model_ref!r}")
            model_ref = model_ref.strip()
            resolved_name = getattr(self, "_model_aliases", {}).get(model_ref, model_ref)

            # Reuse api_key/settings from a matching capability config when the
            # override targets a model the formation already declares. If the
            # same model is declared under multiple capabilities with different
            # api_key/settings, the choice is deterministic: prefer the "text"
            # entry (the general-purpose capability every formation must
            # declare), otherwise the first declared match (dicts preserve
            # declaration order) - not dict-iteration luck.
            text_cfg = self._capability_models.get("text")
            if isinstance(text_cfg, dict) and text_cfg.get("model") == resolved_name:
                base_config = text_cfg
            else:
                base_config = next(
                    (
                        cfg
                        for cfg in self._capability_models.values()
                        if isinstance(cfg, dict) and cfg.get("model") == resolved_name
                    ),
                    None,
                )
            model_config = base_config or {"model": resolved_name}
            model = await self._get_or_create_model(model_config, cache_scope="override")

            observability.observe(
                event_type=observability.ConversationEvents.MODEL_OVERRIDE_APPLIED,
                level=observability.EventLevel.INFO,
                data={
                    "model_ref": model_ref,
                    "resolved_model": resolved_name,
                    "source": source,
                    "task_id": task_id,
                },
                description=f"Model override applied ({source}): {model_ref} -> {resolved_name}",
            )
            return model
        except Exception as e:
            observability.observe(
                event_type=observability.ErrorEvents.MODEL_OVERRIDE_FAILED,
                level=observability.EventLevel.WARNING,
                data={
                    "model_ref": str(model_ref),
                    "source": source,
                    "task_id": task_id,
                    "error": str(e),
                    "error_type": type(e).__name__,
                },
                description=(
                    f"Model override '{model_ref}' ({source}) could not be resolved; "
                    "falling back to the next level in the model hierarchy"
                ),
            )
            return None

    def register_request_model_override(self, request_id: str, model_ref: str) -> None:
        """
        Register a request-scoped model override (e.g. from trigger frontmatter).

        The override applies to LLM calls made while processing the request
        unless a lower level (SOP frontmatter, skill, or step directive)
        specifies its own model. The registry is bounded FIFO so abandoned
        entries cannot accumulate.
        """
        if not request_id or not model_ref:
            return
        registry = self._request_model_overrides
        registry[request_id] = model_ref
        while len(registry) > 256:
            registry.popitem(last=False)

    def get_request_model_override(self, request_id: Optional[str]) -> Optional[str]:
        """Return the model override registered for a request, if any."""
        if not request_id:
            return None
        return self._request_model_overrides.get(request_id)

    async def _initialize_routing_model(self):
        """Initialize the model used for agent routing decisions."""
        try:
            # Get overlord configuration from formation config
            overlord_config = self.formation_config.get("overlord", {})

            # Set custom soul if provided
            overlord_soul = overlord_config.get("soul")
            self.routing_persona = overlord_soul

            # Get overlord.llm config structure
            llm_config = overlord_config.get("llm", {})
            # Fall back to the formation's text model when no overlord-specific model is set
            _text_cfg = self._capability_models.get("text", {})
            _default_routing_model = _text_cfg.get("model", "openai/gpt-5.4-mini")
            _default_routing_api_key = _text_cfg.get("api_key")
            self.routing_model = await self.create_model(
                model=llm_config.get("model", _default_routing_model),
                temperature=llm_config.get("settings", {}).get("temperature", 0.2),
                max_tokens=llm_config.get("settings", {}).get("max_tokens", 2000),
                api_key=llm_config.get("api_key") or _default_routing_api_key,
            )

            # Configure overlord behavior from flattened structure

            # Caching configuration
            caching_config = overlord_config.get("caching", {})
            self.routing_cache_enabled = caching_config.get("enabled", True)
            self.routing_cache_ttl = caching_config.get("ttl", 3600)

            # Additional configuration fields from LLM section
            self.max_extraction_tokens = llm_config.get("max_extraction_tokens", 500)

            # Response configuration
            response_config = overlord_config.get("response", {})
            self.response_format = response_config.get("format", "markdown")
            self.streaming = response_config.get("streaming", False)
            # Stream final-response tokens as incremental `content` SSE
            # events during streaming chat (the terminal `completed`
            # event still carries the full text, so this is additive).
            self.stream_tokens = response_config.get("stream_tokens", True)

            # Resilience is handled by the resilient workflow executor

            # Load workflow configuration
            workflow_config_data = overlord_config.get("workflow", {})

            # Core workflow settings
            self.auto_decomposition = workflow_config_data.get(
                "auto_decomposition", self.enable_workflow_by_default
            )
            self.plan_approval_threshold = workflow_config_data.get("plan_approval_threshold", 7)

            # Set up the SOP system path whenever a formation path is configured.
            # Whether SOPs actually exist on disk is decided downstream by
            # ``SOPSystem.__init__``, which scans ``sops/`` and sets
            # ``self.enabled = True`` only if it finds files with
            # ``type: sop`` frontmatter — so this is presence-based.
            #
            # Historic regression: this used to be gated by
            # ``auto_decomposition``. That gate was wrong: SOP matching
            # is a routing concern (which procedure does this request
            # belong to?), while ``auto_decomposition`` controls whether
            # the LLM-driven workflow decomposer fires for *unmatched*
            # requests. Coupling them at load time meant a formation
            # could ship a populated ``sops/`` directory and have it
            # silently do nothing because an unrelated flag was off —
            # a footgun with no upside. Decoupling here makes the file
            # system the configuration: drop a ``sops/`` directory in
            # and the runtime uses it.
            formation_path = self._configured_services.get("formation_path")
            if formation_path:
                self._sop_formation_path = formation_path
                observability.observe(
                    event_type=observability.SystemEvents.SERVICE_STARTED,
                    level=observability.EventLevel.INFO,
                    data={
                        "service": "sop_system_init",
                        "formation_path": str(formation_path),
                        "status": "deferred",
                    },
                    description=f"SOP system initialization deferred (path={formation_path})",
                )
            if workflow_config_data is not None:
                # Create WorkflowConfig from formation data
                # Parse retry configuration
                retry_data = workflow_config_data.get("retry", {})
                retry_config = RetryConfig(
                    max_attempts=retry_data.get("max_attempts", 3),
                    initial_delay=retry_data.get("initial_delay", 1.0),
                    backoff_factor=retry_data.get("backoff_factor", 2.0),
                    max_delay=retry_data.get("max_delay", 60.0),
                )

                # Parse replanning configuration (workflow-level recovery).
                # All knobs -- including non_replannable_error_patterns -- are
                # parsed and validated by the model; malformed values raise
                # loudly at load time.
                replanning_config = ReplanningConfig.from_formation_data(
                    workflow_config_data.get("replanning", {})
                )

                # Parse timeout configuration
                timeout_data = workflow_config_data.get("timeouts", {})
                timeout_config = TimeoutConfig(
                    task_timeout=timeout_data.get("task_timeout", 300.0),
                    workflow_timeout=timeout_data.get("workflow_timeout", 3600.0),
                    phase_timeout=timeout_data.get("phase_timeout", 600.0),
                    enable_adaptive_timeout=timeout_data.get("enable_adaptive_timeout", True),
                    timeout_multiplier=timeout_data.get("timeout_multiplier", 1.5),
                )

                # Create enhanced workflow config with nested structure
                self.workflow_config = WorkflowConfig(
                    complexity=ComplexityConfig(
                        method=workflow_config_data.get("complexity_method", "llm"),
                        threshold=workflow_config_data.get(
                            "complexity_threshold", self.complexity_threshold
                        ),
                        weights=workflow_config_data.get(
                            "complexity_weights", {"heuristic": 0.4, "llm": 0.4, "custom": 0.2}
                        ),
                    ),
                    routing=RoutingConfig(
                        strategy=TaskRoutingStrategy(
                            workflow_config_data.get("routing_strategy", "capability_based")
                        ),
                        enable_agent_affinity=workflow_config_data.get(
                            "enable_agent_affinity", True
                        ),
                    ),
                    behavior=WorkflowBehaviorConfig(
                        enable_parallel_execution=workflow_config_data.get(
                            "parallel_execution", True
                        ),
                        max_parallel_tasks=workflow_config_data.get("max_parallel_tasks", 5),
                        enable_partial_results=workflow_config_data.get(
                            "enable_partial_results", True
                        ),
                    ),
                    resources=ResourceConfig(
                        enable_limits=workflow_config_data.get("enable_resource_limits", False),
                        max_memory_per_task_mb=workflow_config_data.get("max_memory_per_task_mb"),
                        max_cpu_per_task=workflow_config_data.get("max_cpu_per_task"),
                    ),
                    observability=ObservabilityConfig(
                        enable_detailed_logging=workflow_config_data.get(
                            "enable_detailed_logging", True
                        ),
                        enable_metrics_collection=workflow_config_data.get(
                            "enable_metrics_collection", True
                        ),
                    ),
                    error_recovery_strategy=ErrorRecoveryStrategy(
                        workflow_config_data.get("error_recovery", "retry_with_backoff")
                    ),
                    retry_config=retry_config,
                    timeout=timeout_config,
                    replanning=replanning_config,
                )

                # Update the workflow executor with new config
                if hasattr(self, "workflow_executor"):
                    self.workflow_executor.config = self.workflow_config
                    self._sync_replanning_coordinator()
                if hasattr(self, "workflow_config_manager"):
                    self.workflow_config_manager.base_config = self.workflow_config
                # Update the request analyzer with new config
                if hasattr(self, "request_analyzer"):
                    # Import ComplexityMethod enum for proper type conversion
                    from ..workflow.analyzer import ComplexityMethod

                    # Convert string to enum if needed
                    if isinstance(self.workflow_config.complexity_method, str):
                        self.request_analyzer.complexity_method = ComplexityMethod(
                            self.workflow_config.complexity_method
                        )
                    else:
                        self.request_analyzer.complexity_method = (
                            self.workflow_config.complexity_method
                        )
                    self.request_analyzer.complexity_threshold = (
                        self.workflow_config.complexity_threshold
                    )
                    self.request_analyzer.complexity_weights = (
                        self.workflow_config.complexity_weights
                    )

            # Initialize cache expiry tracking if TTL is configured
            if self.routing_cache_ttl > 0:
                self._routing_cache_expiry: Dict[str, float] = {}

            #  SystemEvents.STARTED (overlord routing)
            #     f"✅ Initialized overlord routing with "
            #     f"cache_enabled={self.routing_cache_enabled}, "
            #     f"ttl={self.routing_cache_ttl}, "
            #     f"max_extraction_tokens={self.max_extraction_tokens}, "
            #     f"response_format={self.response_format}, "
            #     f"auto_decomposition={self.auto_decomposition}, "
            #     f"plan_approval_threshold={self.plan_approval_threshold}"
            # )

        except Exception as e:
            # If initialization fails, log error and raise
            observability.observe(
                event_type=observability.ErrorEvents.SERVICE_UNAVAILABLE,
                level=observability.EventLevel.ERROR,
                data={
                    "error_type": type(e).__name__,
                    "error": str(e),
                    "component": "routing_model_initialization",
                },
                description="Failed to initialize overlord routing model",
            )
            raise RuntimeError("Failed to initialize routing model from overlord.llm config") from e

    def _sync_replanning_coordinator(self) -> None:
        """Wire (or unwire) the workflow-level ReplanningCoordinator.

        Called whenever its inputs change: after the TaskDecomposer is
        created and after the workflow config is (re)parsed. The executor's
        coordinator stays None unless overlord.workflow.replanning.enabled
        is true AND a decomposer exists, preserving the default execution
        path byte-for-byte.
        """
        executor = getattr(self, "workflow_executor", None)
        if executor is None:
            return

        decomposer = getattr(self, "task_decomposer", None)
        replanning_config = getattr(executor.config, "replanning", None)

        if replanning_config is None or not replanning_config.enabled or decomposer is None:
            executor.replanning_coordinator = None
            return

        coordinator = getattr(executor, "replanning_coordinator", None)
        if coordinator is not None and coordinator.decomposer is decomposer:
            # Keep replan history; just refresh the config
            coordinator.config = replanning_config
        else:
            executor.replanning_coordinator = ReplanningCoordinator(
                decomposer=decomposer, config=replanning_config
            )

        observability.observe(
            event_type=observability.SystemEvents.SERVICE_STARTED,
            level=observability.EventLevel.INFO,
            data={
                "service": "workflow_replanning",
                "max_attempts": replanning_config.max_attempts,
                "preserve_successful_outputs": replanning_config.preserve_successful_outputs,
            },
            description=(
                "Workflow replanning enabled " f"(max_attempts={replanning_config.max_attempts})"
            ),
        )

    async def _initialize_extraction_model(self):
        """Initialize the extraction model as an LLM object if needed."""
        try:
            # Only initialize if extraction_model is a string (model name)
            if self.extraction_model and isinstance(self.extraction_model, str):
                # Get overlord configuration for default settings
                overlord_config = self.formation_config.get("overlord", {})
                llm_config = overlord_config.get("llm", {})

                # Create the extraction model with appropriate settings
                self.extraction_model = await self.create_model(
                    model=self.extraction_model,
                    temperature=llm_config.get("settings", {}).get("temperature", 0.2),
                    max_tokens=llm_config.get("settings", {}).get("max_tokens", 2000),
                    api_key=llm_config.get("api_key"),
                )

                # Re-initialize components that use the extraction model
                if hasattr(self, "request_analyzer"):
                    self.request_analyzer.llm = self.extraction_model
                if hasattr(self, "task_decomposer"):
                    # Use overlord.llm.model if available, fallback to text model
                    decomposer_model = None

                    # First try: overlord.llm.model
                    if hasattr(self, "routing_model") and self.routing_model:
                        decomposer_model = self.routing_model
                    # Second try: text capability model
                    elif hasattr(self, "_capability_models") and "text" in self._capability_models:
                        text_model_config = self._capability_models["text"]
                        if isinstance(text_model_config, dict) and "model" in text_model_config:
                            # Create model instance from text capability
                            decomposer_model = await self.create_model(
                                model=text_model_config["model"],
                                temperature=text_model_config.get("settings", {}).get(
                                    "temperature", 0.7
                                ),
                                max_tokens=text_model_config.get("settings", {}).get(
                                    "max_tokens", 2000
                                ),
                                api_key=text_model_config.get("api_key"),
                            )
                        elif isinstance(text_model_config, str):
                            # Simple string model name
                            decomposer_model = await self.create_model(model=text_model_config)
                    # Final fallback: extraction model
                    else:
                        decomposer_model = self.extraction_model

                    self.task_decomposer.llm = decomposer_model
                if hasattr(self, "multimodal_fusion_engine"):
                    self.multimodal_fusion_engine.llm = self.extraction_model
                if hasattr(self, "quality_assessor"):
                    self.quality_assessor.llm = self.extraction_model
                if hasattr(self, "context_aware_response_generator"):
                    self.context_aware_response_generator.llm = self.extraction_model

                # Update the extractor's model if it exists
                if hasattr(self, "extractor") and self.extractor and self.auto_extract_user_info:
                    self.extractor.extraction_model = self.extraction_model

                # Update the clarification system's LLM if it exists
                if hasattr(self, "clarification") and self.clarification:
                    self.clarification.llm = self.extraction_model

                # Also set default_model for fallback
                self.default_model = self.extraction_model

        except Exception as e:
            # Log the initialization failure (was silently ignored before)
            observability.observe(
                event_type=observability.SystemEvents.EXTENSION_FAILED,
                level=observability.EventLevel.WARNING,
                data={
                    "component": "extraction_model_init",
                    "error": str(e),
                    "error_type": type(e).__name__,
                    "model_string": (
                        str(self.extraction_model)
                        if isinstance(self.extraction_model, str)
                        else None
                    ),
                },
                description=f"Failed to initialize extraction model, will try fallback: {str(e)}",
            )

            # Try to use the first available text model as fallback
            try:
                if hasattr(self, "_capability_models") and "text" in self._capability_models:
                    text_model = self._capability_models["text"]
                    if isinstance(text_model, str):
                        self.extraction_model = await self.create_model(model=text_model)
                        self.default_model = self.extraction_model
                        if hasattr(self, "extractor") and self.extractor:
                            self.extractor.extraction_model = self.extraction_model

                        observability.observe(
                            event_type=observability.ServerEvents.SERVER_STARTED,
                            level=observability.EventLevel.INFO,
                            data={"fallback_model": text_model},
                            description="Successfully initialized extraction model with fallback",
                        )
                    elif isinstance(text_model, dict):
                        # Normal case: text capability is a dict with model config
                        if "model" not in text_model:
                            raise ValueError("Text capability config missing 'model' key")
                        self.extraction_model = await self.create_model(
                            model=text_model["model"],
                            api_key=text_model.get("api_key"),
                            **text_model.get("settings", {}),
                        )
                        self.default_model = self.extraction_model
                        if hasattr(self, "extractor") and self.extractor:
                            self.extractor.extraction_model = self.extraction_model

                        observability.observe(
                            event_type=observability.ServerEvents.SERVER_STARTED,
                            level=observability.EventLevel.INFO,
                            data={"fallback_model": text_model["model"]},
                            description="Successfully initialized extraction model with fallback",
                        )
                    elif hasattr(text_model, "generate_text"):
                        # It's already an LLM object
                        self.extraction_model = text_model
                        self.default_model = self.extraction_model
                        if hasattr(self, "extractor") and self.extractor:
                            self.extractor.extraction_model = self.extraction_model
            except Exception as fallback_error:
                # If even fallback fails, disable extraction
                observability.observe(
                    event_type=observability.SystemEvents.EXTENSION_FAILED,
                    level=observability.EventLevel.ERROR,
                    data={"error": str(fallback_error), "action": "disabling_auto_extraction"},
                    description="Could not initialize any extraction model, disabling auto-extraction",
                )
                self.auto_extract_user_info = False
                if hasattr(self, "extractor") and self.extractor:
                    self.extractor.auto_extract = False

    async def _initialize_collections(self):
        """Ensure required collections exist in long-term memory."""
        if self.long_term_memory:
            # Use the predefined collections with their descriptions
            for collection_name, description in MEMORY_COLLECTIONS.items():
                try:
                    # Check if this is a Memobase instance (wraps LongTermMemory)
                    if hasattr(self.long_term_memory, "long_term_memory"):
                        # The LongTermMemory class ensures collections exist when adding memories
                        # For PostgreSQL/SQLite backends, collections are created on first use
                        # We'll log the intended collections for visibility
                        pass  # REMOVE - line 2738 (DEBUG runtime trace: collection registration)
                    else:
                        # Direct LongTermMemory instance (SQLite)
                        pass  # REMOVE - line 2751 (DEBUG runtime trace: collection registration)

                except Exception as e:
                    observability.observe(
                        event_type=observability.ErrorEvents.INTERNAL_ERROR,
                        level=observability.EventLevel.WARNING,
                        data={"collection_name": collection_name, "error": str(e)},
                        description=f"Failed to register collection '{collection_name}': {str(e)}",
                    )

    def _initialize_a2a_client_factory(self):
        """Initialize the A2A ClientFactory with AgentTransport registered.

        In a2a-sdk 1.0, ClientFactory.register takes a `TransportProducer`
        callable `(AgentCard, str, ClientConfig) -> ClientTransport` rather
        than a transport instance. We close over a single in-memory
        AgentTransport and return it from the producer; the overlord also
        keeps a direct reference (`self.agent_transport`) so callers that
        need the transport synchronously don't have to round-trip through
        ClientFactory.
        """
        try:
            from a2a.client import ClientConfig, ClientFactory

            from ...services.a2a.agent_transport import AgentTransport

            config = ClientConfig()
            self.client_factory = ClientFactory(config)

            agent_transport = AgentTransport(overlord=self)
            self.agent_transport = agent_transport

            def _agent_transport_producer(_card, _url, _cfg):
                return agent_transport

            self.client_factory.register("agent", _agent_transport_producer)

        except Exception as e:
            # Log error but don't fail - A2A is optional
            observability.observe(
                event_type=observability.ErrorEvents.A2A_MESSAGE_HANDLING_FAILED,
                level=observability.EventLevel.WARNING,
                data={"error": str(e)},
                description=f"Failed to initialize A2A ClientFactory: {str(e)}",
            )
            self.client_factory = None
            self.agent_transport = None

    async def send_a2a_message(
        self,
        source_agent_id: str,
        target_agent_info: Dict[str, Any],
        message: Union[str, Dict[str, Any]],
        message_type: str = "request",
        context: Optional[Dict[str, Any]] = None,
        wait_for_response: bool = True,
        timeout: int = 30,
    ) -> Optional[Dict[str, Any]]:
        """
        Send A2A message using unified protocol with appropriate transport.

        This method provides the interface for agents to send messages to other agents
        (internal or external) using the same A2A protocol. The transport is determined
        by the target agent's URL.

        Args:
            source_agent_id: ID of the sending agent
            target_agent_info: Agent info dict with 'url' field (agent:// or http://)
            message: Message content (string or dict)
            message_type: Type of message (request, response, etc.)
            context: Optional context data
            wait_for_response: Whether to wait for a response
            timeout: Timeout in seconds

        Returns:
            Response from target agent if wait_for_response is True
        """
        if not target_agent_info.get("url"):
            raise ValueError("Target agent info must include 'url' field")

        return await self.unified_a2a.send_a2a_message(
            source_agent_id=source_agent_id,
            target_agent_url=target_agent_info["url"],
            message=message,
            message_type=message_type,
            context=context,
            wait_for_response=wait_for_response,
            timeout=timeout,
        )

    async def create_model(
        self,
        model: str = "openai/gpt-5.4",
        api_key: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        max_retries: Optional[int] = None,
        fallback_model: Optional[str] = None,
        **kwargs,
    ) -> LLM:
        """
        Create a model instance using the unified Model class with secrets support.

        This method creates a model using the provider/model-name format and supports
        GitHub Actions-style secrets interpolation in the api_key parameter.
        It's the preferred way to create models for use with agents.

        Args:
            model: The model to use in "provider/model-name" format (e.g., "openai/gpt-5.4").
                This format works across all supported providers.
            api_key: API key for the provider. Supports secrets interpolation with
                ${{ secrets.NAME }} syntax. If None, will attempt to use
                environment variables based on the provider.
            temperature: The temperature parameter for generation. Controls randomness
                where higher values produce more random outputs.
            max_tokens: Maximum tokens to generate in responses. If None, uses
                provider defaults.
            max_retries: Maximum retry attempts for the same model. If None, uses
                formation defaults.
            fallback_model: Fallback model if primary model fails. If None, uses
                formation defaults.
            **kwargs: Additional parameters passed directly to the model.

        Returns:
            A Model instance ready to use with agents.
        """
        # Interpolate secrets in api_key if provided and contains secrets references
        final_api_key = api_key
        if api_key and "${{ secrets." in api_key:
            try:
                interpolated_config = await self.interpolate_secrets({"api_key": api_key})
                final_api_key = interpolated_config.get("api_key", api_key)
            except Exception as e:
                observability.observe(
                    event_type=observability.ErrorEvents.SECRET_INTERPOLATION_FAILED,
                    level=observability.EventLevel.WARNING,
                    data={
                        "error_type": type(e).__name__,
                        "error": str(e),
                        "component": "agent_model_api_key_interpolation",
                    },
                    description="Failed to interpolate API key for agent model, using original value",
                )
                # Continue with original api_key

        # Apply global LLM settings with parameter overrides
        final_max_retries = max_retries or self._global_llm_settings.get("max_retries", 3)
        final_fallback_model = fallback_model or self._global_llm_settings.get("fallback_model")

        # Create and return a new model instance
        return LLM(
            model=model,
            api_key=final_api_key,
            temperature=temperature,
            max_tokens=max_tokens,
            max_retries=final_max_retries,
            fallback_model=final_fallback_model,
            **kwargs,
        )

    # ===================================================================
    # MEMORY ACCESS METHODS
    # ===================================================================

    async def add_to_buffer_memory(
        self,
        message: Any,
        metadata: Optional[Dict[str, Any]] = None,
        agent_id: Optional[str] = None,
    ) -> bool:
        """
        Add a message to the overlord's buffer memory.

        This method stores a message in the working buffer memory, which maintains
        context for ongoing conversations. The buffer memory provides recent message
        history and context for agents during conversation.

        Args:
            message: The message to add. Can be text or a vector embedding.
                For text messages, if buffer_memory has an embedding model,
                it will automatically generate the embedding.
            metadata: Optional metadata to associate with the message.
                Useful for filtering during retrieval (e.g., by topic, importance).
            agent_id: Optional agent ID to include in metadata.
                Used to track which agent was involved with this message.

        Returns:
            True if added successfully, False if buffer_memory is not available
            or an error occurred during addition.
        """
        return await self.buffer_memory_manager.add_to_buffer_memory(message, metadata, agent_id)

    async def add_to_long_term_memory(
        self,
        content: str,
        metadata: Optional[Dict[str, Any]] = None,
        embedding: Optional[List[float]] = None,
        agent_id: Optional[str] = None,
        user_id: Any = None,
    ) -> Optional[str]:
        """
        Add content to the overlord's long-term memory.

        This method stores information in the persistent long-term memory system,
        which maintains knowledge across sessions. Content added to long-term memory
        will be available for semantic retrieval in future conversations.

        Args:
            content: The text content to store. This should be meaningful information
                that's worth retaining for future reference.
            metadata: Optional metadata to associate with the content.
                Useful for categorization and filtering (e.g., by topic, importance).
            embedding: Optional pre-computed embedding vector.
                If provided, skips the embedding generation step.
            agent_id: Optional agent ID to include in metadata.
                Used to track which agent was the source of this information.
            user_id: Optional user ID for multi-user support.
                Required when using Memobase in multi-user mode.

        Returns:
            The ID of the newly created memory entry if successful, None otherwise.
            This ID can be used for later updating or deleting the specific memory.
        """
        return await self.persistent_memory_manager.add_to_long_term_memory(
            content, metadata, embedding, agent_id, user_id
        )

    async def search_memory(
        self,
        query: str,
        agent_id: Optional[str] = None,
        k: int = 5,
        use_long_term: bool = True,
        user_id: Any = None,
        filter_metadata: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Search the overlord's memory systems for relevant information.

        This method performs a semantic search across available memory systems to find
        information relevant to the provided query. It can search both buffer memory
        (for recent context) and long-term memory (for persistent knowledge), combining
        the results into a single unified list.

        Args:
            query: The query text to search for. This will be used for semantic matching
                to find relevant information.
            agent_id: Optional agent ID to filter results by.
                Only returns memories associated with this specific agent.
            k: The number of results to return. Controls the maximum size of the result list.
            use_long_term: Whether to search long-term memory.
                If False, only searches buffer memory.
            user_id: Optional user ID for multi-user support.
                Required when using Memobase in multi-user mode.
            filter_metadata: Additional metadata filters to apply.
                Restricts results to those matching the specified metadata criteria.

        Returns:
            A list of relevant memory items, each as a dictionary with:
            - "text": The content text of the memory
            - "metadata": Associated metadata for the memory
            - "distance": Semantic distance score (lower is more relevant)
            - "source": The memory system source ("buffer" or "long_term")

            Results are sorted by relevance (lowest distance first).
        """
        return await self.buffer_memory_manager.search_buffer_memory(
            query, agent_id, k, use_long_term, user_id, filter_metadata
        )

    async def clear_memory(
        self,
        clear_long_term: bool = False,
        agent_id: Optional[str] = None,
        user_id: Any = None,
    ) -> None:
        """
        Clear memory for the specified agent or user.

        This method removes items from memory systems based on the provided filters.
        It can clear both buffer memory and optionally long-term memory, with filters
        for specific agents or users.

        Args:
            clear_long_term: Whether to clear long-term memory as well.
                If False, only clears buffer memory.
            agent_id: Optional agent ID to filter by.
                Only clears memories associated with this specific agent.
            user_id: Optional user ID for multi-user support.
                Only clears memories for this specific user (requires Memobase).
        """
        await self.buffer_memory_manager.clear_buffer_memory(agent_id)
        if clear_long_term:
            await self.persistent_memory_manager.clear_long_term_memory(user_id, agent_id)

    async def clear_all_memories(self, clear_long_term: bool = False) -> None:
        """
        Clear the memories for all agents.

        This is a convenience method that clears all memory without any agent
        or user filters. It's effectively a wrapper around clear_memory()
        without an agent_id filter.

        Args:
            clear_long_term: Whether to clear long-term memories as well.
                If False, only clears buffer memory.
        """
        await self.clear_memory(clear_long_term=clear_long_term)

        # SystemEvents.MEMORY_CLEAR

    # ===================================================================
    # AGENT MANAGEMENT
    # ===================================================================

    def get_agent(self, agent_id: Optional[str] = None) -> Agent:
        """
        Get an agent by ID.

        This method retrieves a specific agent by its ID, or the default agent
        if no ID is provided.

        Args:
            agent_id: The ID of the agent to get. If None, the default agent
                will be returned.

        Returns:
            The requested agent.

        Raises:
            ValueError: If no agent with the given ID exists, or if no default
                agent has been set when agent_id is None.
        """
        # Use default agent if no ID is provided
        if agent_id is None:
            if self.default_agent_id is None:
                raise ValueError("No default agent has been set")
            agent_id = self.default_agent_id

        # Get the agent
        if agent_id not in self.agents:
            # ErrorEvents.RESOURCE_NOT_FOUND
            raise ValueError(f"No agent with ID '{agent_id}' exists")

        return self.agents[agent_id]

    async def add_agent_runtime(self, processed_config: Dict[str, Any]) -> None:
        """
        Atomically add a new agent to the overlord at runtime.

        This method handles the complete agent addition process including:
        - Agent creation and validation
        - State updates with proper locking
        - Workflow component updates
        - Rollback on failure

        Note: This method uses asyncio.Lock and assumes all calls occur within
        the same event loop. For cross-thread operations, use Formation's
        thread-safe methods instead.

        Args:
            processed_config: Processed agent configuration dictionary
                            (after secrets processing and validation)

        Raises:
            ValueError: If agent ID is missing or already exists
            RuntimeError: If agent creation fails
        """
        agent_id = processed_config.get("id")
        if not agent_id:
            raise ValueError("Agent configuration missing 'id' field")

        # Acquire lock for thread-safe agent addition
        async with self._agent_add_lock:
            # Check if agent already exists (double-check inside lock)
            if agent_id in self.agents:
                raise ValueError(f"Agent with id '{agent_id}' already exists in overlord")

            # Track original state for rollback
            agent_created = False
            metadata_added = False
            workflow_updated = False

            try:
                # Create the agent instance first (before any mutations)
                agent = await self._create_agent_from_config(processed_config)

                # Now perform all critical mutations together
                # Add to agents dictionary atomically
                self.agents[agent_id] = agent
                agent_created = True

                # Store agent metadata for routing
                self._store_agent_routing_metadata(agent_id, processed_config, agent=agent)
                metadata_added = True

                # Update workflow components only after all critical operations succeed
                await self._update_workflow_components_for_agent(agent_id, agent)
                workflow_updated = True

                # Log successful addition
                observability.observe(
                    event_type=observability.SystemEvents.AGENT_ADDED,
                    level=observability.EventLevel.INFO,
                    data={
                        "agent_id": agent_id,
                        "agent_name": processed_config.get("name", agent_id),
                        "source": processed_config.get("source", "unknown"),
                    },
                    description=f"Agent '{agent_id}' successfully added to overlord at runtime",
                )

            except Exception as e:
                # Rollback on failure - reverse order of operations

                # Rollback workflow components if they were updated
                if workflow_updated:
                    try:
                        # Remove agent from workflow components
                        if hasattr(self, "task_decomposer") and self.task_decomposer is not None:
                            if hasattr(self.task_decomposer, "agent_registry"):
                                # Remove the agent from registry
                                self.task_decomposer.agent_registry.pop(agent_id, None)

                        if (
                            hasattr(self, "workflow_executor")
                            and self.workflow_executor is not None
                        ):
                            if hasattr(self.workflow_executor, "agent_registry"):
                                self.workflow_executor.agent_registry.pop(agent_id, None)
                    except Exception as rollback_error:
                        # Log rollback failure but continue with other rollbacks
                        observability.observe(
                            event_type=observability.ErrorEvents.INTERNAL_ERROR,
                            level=observability.EventLevel.WARNING,
                            data={
                                "agent_id": agent_id,
                                "rollback_error": str(rollback_error),
                            },
                            description=f"Failed to rollback workflow components for agent '{agent_id}'",
                        )

                # Rollback metadata
                if metadata_added:
                    self.agent_metadata.pop(agent_id, None)
                    self.agent_descriptions.pop(agent_id, None)

                # Rollback agent creation
                if agent_created and agent_id in self.agents:
                    del self.agents[agent_id]

                # Log the failure
                observability.observe(
                    event_type=observability.ErrorEvents.AGENT_CREATION_FAILED,
                    level=observability.EventLevel.ERROR,
                    data={
                        "agent_id": agent_id,
                        "error": str(e),
                        "error_type": type(e).__name__,
                    },
                    description=f"Failed to add agent '{agent_id}' to overlord: {str(e)}",
                )

                # Re-raise with context
                raise RuntimeError(f"Failed to add agent '{agent_id}' to overlord: {str(e)}") from e

    async def _update_workflow_components_for_agent(self, agent_id: str, agent: Any) -> None:
        """
        Update all workflow components when an agent is added.

        This method ensures all workflow-related components are properly updated
        when a new agent is added to the overlord.

        Args:
            agent_id: The ID of the newly added agent
            agent: The agent instance

        Raises:
            AttributeError: If critical workflow components have unexpected structure
        """
        update_failures = []

        # Update task decomposer's agent registry
        if hasattr(self, "task_decomposer") and self.task_decomposer is not None:
            try:
                # Ensure task decomposer has agent_registry attribute
                if not hasattr(self.task_decomposer, "agent_registry"):
                    raise AttributeError(
                        "TaskDecomposer missing expected 'agent_registry' attribute"
                    )

                # Update the registry with current agents
                self.task_decomposer.agent_registry = self.agents

            except AttributeError as e:
                # This is a critical error - the component structure has changed
                update_failures.append(("task_decomposer", e))
                observability.observe(
                    event_type=observability.ErrorEvents.CONFIGURATION_ERROR,
                    level=observability.EventLevel.ERROR,
                    data={
                        "component": "task_decomposer",
                        "agent_id": agent_id,
                        "error": str(e),
                        "error_type": "AttributeError",
                    },
                    description=f"Task decomposer has unexpected structure: {str(e)}",
                )
            except Exception as e:
                # Log unexpected errors but continue
                observability.observe(
                    event_type=observability.ErrorEvents.INTERNAL_ERROR,
                    level=observability.EventLevel.WARNING,
                    data={
                        "component": "task_decomposer",
                        "agent_id": agent_id,
                        "error": str(e),
                        "error_type": type(e).__name__,
                    },
                    description=f"Unexpected error updating task decomposer for agent '{agent_id}': {str(e)}",
                )

        # Update workflow executor's agent registry
        if hasattr(self, "workflow_executor") and self.workflow_executor is not None:
            try:
                # Ensure workflow executor has agent_registry attribute
                if not hasattr(self.workflow_executor, "agent_registry"):
                    raise AttributeError(
                        "WorkflowExecutor missing expected 'agent_registry' attribute"
                    )

                # Update the registry with current agents
                self.workflow_executor.agent_registry = self.agents

            except AttributeError as e:
                # This is a critical error - the component structure has changed
                update_failures.append(("workflow_executor", e))
                observability.observe(
                    event_type=observability.ErrorEvents.CONFIGURATION_ERROR,
                    level=observability.EventLevel.ERROR,
                    data={
                        "component": "workflow_executor",
                        "agent_id": agent_id,
                        "error": str(e),
                        "error_type": "AttributeError",
                    },
                    description=f"Workflow executor has unexpected structure: {str(e)}",
                )
            except Exception as e:
                # Log unexpected errors but continue
                observability.observe(
                    event_type=observability.ErrorEvents.INTERNAL_ERROR,
                    level=observability.EventLevel.WARNING,
                    data={
                        "component": "workflow_executor",
                        "agent_id": agent_id,
                        "error": str(e),
                        "error_type": type(e).__name__,
                    },
                    description=f"Unexpected error updating workflow executor for agent '{agent_id}': {str(e)}",
                )

        # If there were critical structural errors, raise them
        if update_failures:
            error_msg = "; ".join([f"{comp}: {err}" for comp, err in update_failures])
            raise AttributeError(f"Critical workflow component structure errors: {error_msg}")

    async def remove_agent(self, agent_id: str) -> bool:
        """
        Remove agent using "delete when done" pattern - actual deletion happens when safe.

        This method marks an agent for removal but only deletes it when it's not busy
        handling requests. This prevents dangling request IDs and ensures graceful
        agent removal.

        Args:
            agent_id: The ID of the agent to remove.

        Returns:
            True if the agent was marked for removal successfully.

        Raises:
            AgentNotFoundError: If no agent with the given ID exists.
            AgentHasDependentsError: If other agents depend on this agent.
        """
        if agent_id not in self.agents:
            raise AgentNotFoundError(f"Agent '{agent_id}' not found")

        # Check for dependent agents
        dependent_agents = self._get_dependent_agents(agent_id)
        if dependent_agents:
            raise AgentHasDependentsError(
                f"Cannot remove agent '{agent_id}' - other agents depend on it: {dependent_agents}"
            )

        # Mark for deletion - actual removal happens when no longer active
        await self.active_agent_tracker.mark_agent_for_deletion(agent_id)

        if await self.active_agent_tracker.is_agent_busy(agent_id):
            observability.observe(
                event_type=observability.SystemEvents.AGENT_REMOVED,
                level=observability.EventLevel.INFO,
                data={"agent_id": agent_id, "removal_status": "deferred", "reason": "agent_busy"},
                description=f"Agent '{agent_id}' marked for deletion - will be removed when current request completes",
            )
        else:
            observability.observe(
                event_type=observability.SystemEvents.AGENT_REMOVED,
                level=observability.EventLevel.INFO,
                data={"agent_id": agent_id, "removal_status": "immediate", "reason": "agent_idle"},
                description=f"Agent '{agent_id}' removed immediately (not busy)",
            )

        return True

    async def _deregister_agent_from_external_registry(self, agent_id: str):
        """Helper to deregister a single agent from external registry."""
        if hasattr(self, "a2a_coordinator") and self.a2a_coordinator.external_registry_enabled:
            if hasattr(self, "inbound_registry_client") and self.inbound_registry_client:
                try:
                    await self.a2a_coordinator.deregister_agent_from_external_registry(agent_id)
                    observability.observe(
                        event_type=observability.SystemEvents.AGENT_DEREGISTRATION_COMPLETED,
                        level=observability.EventLevel.DEBUG,
                        data={"agent_id": agent_id, "registry": "external"},
                        description=f"Successfully deregistered agent {agent_id} from external registry",
                    )
                except Exception as e:
                    # Log error but don't fail the removal
                    observability.observe(
                        event_type=observability.ErrorEvents.A2A_MESSAGE_HANDLING_FAILED,
                        level=observability.EventLevel.WARNING,
                        data={
                            "agent_id": agent_id,
                            "error_type": type(e).__name__,
                            "error_message": str(e),
                            "operation": "external_deregistration",
                        },
                        description=f"Failed to deregister agent {agent_id} from external registry: {str(e)}",
                    )

    async def _deregister_all_agents_from_external_registry(self):
        """Helper to deregister all agents from external registry."""
        if hasattr(self, "a2a_coordinator") and self.a2a_coordinator.external_registry_enabled:
            if hasattr(self, "inbound_registry_client") and self.inbound_registry_client:
                # Deregister all agents concurrently
                # Create a static copy of keys to avoid RuntimeError if dict changes during iteration
                deregistration_tasks = []
                for agent_id in list(self.agents.keys()):
                    task = self.a2a_coordinator.deregister_agent_from_external_registry(agent_id)
                    deregistration_tasks.append(task)

                if deregistration_tasks:
                    # Wait for all deregistrations with timeout
                    try:
                        await asyncio.wait_for(
                            asyncio.gather(*deregistration_tasks, return_exceptions=True),
                            timeout=5.0,
                        )
                    except asyncio.TimeoutError:
                        pass  # Continue even if deregistration times out

    async def _actually_delete_agent(self, agent_id: str):
        """Actually delete the agent (called by active_agent_tracker)."""
        if agent_id in self.agents:
            # Deregister from external registries if configured
            self._create_tracked_task(
                self._deregister_agent_from_external_registry(agent_id),
                name=f"deregister_agent_{agent_id}",
            )

            # Note: Cache invalidation removed - the caching system was never used

            # Cleanup agent if it has cleanup logic
            agent = self.agents[agent_id]
            if hasattr(agent, "cleanup"):
                await agent.cleanup()

            # Remove the agent
            del self.agents[agent_id]

            # Update default agent if necessary
            if hasattr(self, "default_agent_id") and self.default_agent_id == agent_id:
                # Set the first available agent as default, or None if no agents remain
                self.default_agent_id = next(iter(self.agents)) if self.agents else None

            pass  # REMOVED: init-phase observe() call

    async def _actually_shutdown_overlord(self):
        """Actually shutdown overlord (called by active_agent_tracker)."""

        # Deregister all agents from external registry before shutdown
        await self._deregister_all_agents_from_external_registry()

        # Wait for background tasks to complete
        if hasattr(self, "_background_tasks") and self._background_tasks:
            observability.observe(
                event_type=observability.SystemEvents.OVERLORD_SHUTDOWN,
                level=observability.EventLevel.INFO,
                data={"background_tasks_count": len(self._background_tasks)},
                description=f"Waiting for {len(self._background_tasks)} background tasks to complete",
            )

            # Wait for tasks with a reasonable timeout
            await self._wait_for_background_tasks(timeout=30.0)

        # Stop scheduler service if running
        if hasattr(self, "scheduler_service") and self.scheduler_service:
            try:
                await self.scheduler_service.stop()
            except Exception as e:
                observability.observe(
                    event_type=observability.ErrorEvents.INTERNAL_ERROR,
                    level=observability.EventLevel.WARNING,
                    data={"error": str(e), "service": "scheduler"},
                    description=f"Error stopping scheduler service: {e}",
                )

        # Stop the knowledge graph periodic extraction loop if running
        if getattr(self, "knowledge_graph", None):
            try:
                await self.knowledge_graph.stop()
            except Exception as e:
                observability.observe(
                    event_type=observability.ErrorEvents.INTERNAL_ERROR,
                    level=observability.EventLevel.WARNING,
                    data={"error": str(e), "service": "knowledge_graph"},
                    description=f"Error stopping knowledge graph service: {e}",
                )

        # Stop the tuning loop if running
        if getattr(self, "tuning_service", None):
            try:
                await self.tuning_service.stop()
            except Exception as e:
                observability.observe(
                    event_type=observability.ErrorEvents.INTERNAL_ERROR,
                    level=observability.EventLevel.WARNING,
                    data={"error": str(e), "service": "tuning"},
                    description=f"Error stopping tuning service: {e}",
                )

        # Stop the captain's log summarization loop if running
        if getattr(self, "captains_log", None):
            try:
                await self.captains_log.stop()
            except Exception as e:
                observability.observe(
                    event_type=observability.ErrorEvents.INTERNAL_ERROR,
                    level=observability.EventLevel.WARNING,
                    data={"error": str(e), "service": "captains_log"},
                    description=f"Error stopping captain's log service: {e}",
                )

        # Stop the memory event substrate's hard-purge loop if running
        if getattr(self, "memory_events", None):
            try:
                await self.memory_events.stop()
            except Exception as e:
                observability.observe(
                    event_type=observability.ErrorEvents.INTERNAL_ERROR,
                    level=observability.EventLevel.WARNING,
                    data={"error": str(e), "service": "memory_events"},
                    description=f"Error stopping memory event service: {e}",
                )

        # Stop the artifact memory retention sweep loop if running
        if getattr(self, "artifact_memory", None):
            try:
                await self.artifact_memory.stop()
            except Exception as e:
                observability.observe(
                    event_type=observability.ErrorEvents.INTERNAL_ERROR,
                    level=observability.EventLevel.WARNING,
                    data={"error": str(e), "service": "artifact_memory"},
                    description=f"Error stopping artifact memory service: {e}",
                )

        # Stop the memory lint background loop (Memory Revamp Phase 5)
        if getattr(self, "memory_lint", None):
            try:
                await self.memory_lint.stop()
            except Exception as e:
                observability.observe(
                    event_type=observability.ErrorEvents.INTERNAL_ERROR,
                    level=observability.EventLevel.WARNING,
                    data={"error": str(e), "service": "memory_lint"},
                    description=f"Error stopping memory lint service: {e}",
                )

        observability.observe(
            event_type=observability.SystemEvents.OVERLORD_SHUTDOWN,
            level=observability.EventLevel.INFO,
            data={"active_requests": 0},
            description="Overlord shutdown complete - no active requests remaining",
        )
        # Additional cleanup logic here if needed

    def _get_dependent_agents(self, agent_id: str) -> List[str]:
        """Find agents that depend on the given agent."""
        dependents = []
        for other_agent_id, other_agent in self.agents.items():
            if other_agent_id != agent_id:
                # Check if other agent has dependencies configuration
                if hasattr(other_agent, "config") and isinstance(other_agent.config, dict):
                    dependencies = other_agent.config.get("dependencies", [])
                    if agent_id in dependencies:
                        dependents.append(other_agent_id)
        return dependents

    def set_default_agent(self, agent_id: str) -> None:
        """
        Set the default agent for the overlord.

        The default agent is used when no specific agent is specified for a message,
        or when agent routing fails.

        Args:
            agent_id: The ID of the agent to set as default.
                Must refer to an agent that has been registered with this overlord.

        Raises:
            ValueError: If no agent with the given ID exists.
        """
        if agent_id not in self.agents:
            raise ValueError(f"No agent with ID '{agent_id}' exists")

        self.default_agent_id = agent_id

    async def run_agent(
        self, input_text: str, agent_id: Optional[str] = None, use_memory: bool = True
    ) -> str:
        """
        Run an agent on an input text and return the text response.

        This is a high-level convenience method that handles the common case of
        sending a text message to an agent and receiving a text response.

        Args:
            input_text: The input text to process. This is the user's message
                or query that will be sent to the agent.
            agent_id: Optional ID of the agent to use. If None, the default agent will be used.
                Must refer to an agent registered with this overlord.
            use_memory: Whether to use memory for context. If True, the agent will
                have access to relevant memories when processing the message.

        Returns:
            The agent's response as a string.

        Raises:
            ValueError: If no agent with the given ID exists, or if no default
                agent has been set when agent_id is None.
        """
        # Get the agent
        agent = self.get_agent(agent_id)

        # Run the agent
        return await agent.run(input_text, use_memory=use_memory)

    async def select_agent_for_message(
        self,
        message: str,
        request_id: Optional[str] = None,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
    ) -> str:
        """
        Select the most appropriate agent for a given message using intelligent routing.

        This method analyzes the content of a message and determines which agent is best
        suited to handle it, based on agent descriptions and capabilities. It uses the
        routing model to make this determination with intelligent fallbacks.

        Args:
            message: The message to route. This is the user's message or query
                that needs to be directed to an appropriate agent.
            request_id: Optional request ID for request-scoped agent exclusion
            session_id: Optional session ID for follow-up routing context
            user_id: Optional user ID for artifact routing awareness
                (Artifact Memory Phase 2)

        Returns:
            The ID of the selected agent. This will always be a valid agent ID
            registered with this overlord.

        Raises:
            ValueError: If no agents are available in the overlord.
        """
        return await self.agent_router.select_agent_for_message(
            message, request_id, session_id=session_id, user_id=user_id
        )

    async def list_agents(self) -> Dict[str, Dict[str, Any]]:
        """
        List all registered agents with their status information.

        Returns a dictionary containing information about all registered agents
        including their descriptions, registration status, and current activity status.
        This is useful for getting an overview of available agents in the formation.

        Returns:
            Dict[str, Dict[str, Any]]: Dictionary where keys are agent IDs and values
                contain agent information including 'description', 'default' status,
                'status' (idle/busy/pending_deletion), and 'is_busy' flag.

        Example:
            >>> agents = await overlord.list_agents()
            >>> print(agents)
            {
                'assistant': {
                    'description': 'General purpose assistant',
                    'default': True,
                    'status': 'idle',
                    'is_busy': False
                },
                'researcher': {
                    'description': 'Research specialist',
                    'default': False,
                    'status': 'busy',
                    'is_busy': True
                }
            }
        """
        agent_info = {}
        for agent_id in self.agents.keys():
            is_busy = await self.active_agent_tracker.is_agent_busy(agent_id)
            pending_deletions = await self.active_agent_tracker.get_pending_deletions()
            is_pending_deletion = agent_id in pending_deletions

            status = "busy" if is_busy else "idle"
            if is_pending_deletion:
                status = "pending_deletion"

            agent_info[agent_id] = {
                "description": self.agent_descriptions.get(agent_id, ""),
                "default": agent_id == getattr(self, "default_agent_id", None),
                "status": status,
                "is_busy": is_busy,
            }

        return agent_info

    def get_available_agents_for_a2a(
        self, requesting_agent_id: str, capability_filter: Optional[List[str]] = None
    ) -> Dict[str, Dict[str, Any]]:
        """
        Get available agents for A2A (Agent-to-Agent) communication.

        This is the simple discovery mechanism for local formations where all agents
        are managed by the same Overlord. Agents can call this to discover other
        agents they can communicate with.

        Args:
            requesting_agent_id: ID of the agent making the discovery request
            capability_filter: Optional list of required capabilities to filter by

        Returns:
            Dict mapping agent_id to agent information including:
            - description: Agent's description
            - capabilities: Agent's available capabilities (if any)
            - status: 'active' (always active if in registry)

        Example:
            >>> # Agent A discovers other agents
            >>> available = overlord.get_available_agents_for_a2a('weather-agent')
            >>> print(available)
            {
                'calendar-agent': {
                    'description': 'Manages calendar events',
                    'capabilities': ['calendar_lookup', 'schedule_meeting'],
                    'status': 'active'
                }
            }
        """
        return self.a2a_coordinator.get_available_agents_for_a2a(
            requesting_agent_id=requesting_agent_id, capability_filter=capability_filter
        )

    async def handle_user_information_extraction(
        self,
        user_message: str,
        agent_response: str,
        user_id: Any,
        agent_id: str,
        extraction_model: Optional[LLM] = None,
        session_id: Any = None,
    ) -> None:
        """
        Handle the process of extracting user information from a conversation turn.

        This method centralizes the logic for automatic extraction of user information.
        When enabled, it analyzes conversation messages to identify and store important
        user details like preferences, facts, and context information.

        The extraction runs asynchronously to avoid blocking the main conversation flow,
        and uses message counting to throttle extraction frequency.

        Args:
            user_message: The message to analyze (may be enhanced with context).
            agent_response: The agent's response to the user. This provides
                context for understanding the user's message.
            user_id: The user's ID. Required for storing extracted information.
                Anonymous users (user_id=0) are skipped.
            agent_id: The agent's ID that handled the conversation.
                Used for metadata and context.
            extraction_model: Optional model to use for extraction.
                If provided, overrides the default extraction model.
        """
        # DEBUG: Log before coordinator call
        observability.observe(
            event_type=observability.ConversationEvents.REQUEST_VALIDATED,
            level=observability.EventLevel.INFO,
            data={
                "operation": "overlord_calling_coordinator",
                "has_coordinator": hasattr(self, "extraction_coordinator")
                and bool(self.extraction_coordinator),
                "user_id": str(user_id),
            },
            description="Overlord about to call extraction coordinator",
        )

        try:
            await self.extraction_coordinator.handle_user_information_extraction(
                user_message,
                agent_response,
                user_id,
                agent_id,
                extraction_model,
                session_id=session_id,
            )
            # DEBUG: Log after coordinator call
            observability.observe(
                event_type=observability.ConversationEvents.REQUEST_VALIDATED,
                level=observability.EventLevel.INFO,
                data={
                    "operation": "coordinator_call_completed",
                    "user_id": str(user_id),
                },
                description="Coordinator call completed successfully",
            )
        except Exception as coord_error:
            observability.observe(
                event_type=observability.ErrorEvents.INTERNAL_ERROR,
                level=observability.EventLevel.ERROR,
                data={
                    "operation": "coordinator_call_failed",
                    "error": str(coord_error),
                    "error_type": type(coord_error).__name__,
                },
                description=f"Coordinator call failed: {coord_error}",
            )

    async def extract_user_information(
        self,
        user_message: str,
        agent_response: str,
        user_id: Any,
        agent_id: str,
        extraction_model=None,
        session_id: Any = None,
    ) -> None:
        """Extract user information from conversation (delegates to handle method)."""
        await self.handle_user_information_extraction(
            user_message, agent_response, user_id, agent_id, extraction_model, session_id=session_id
        )

    async def get_user_synopsis(self, external_user_id: str) -> str:
        """
        Get formatted user synopsis for message enhancement.

        Args:
            external_user_id: External user ID (what dev sends us)

        Returns:
            Formatted synopsis string or empty string
        """
        return await self.user_context_manager.get_user_synopsis(external_user_id)

    async def _add_to_long_term_memory(
        self,
        content: str,
        metadata: Dict[str, Any],
        user_id: Optional[str],
    ) -> None:
        """
        Helper method to add content to long-term memory.

        Args:
            content: The content to store
            metadata: Metadata to associate with the content
            user_id: External user ID
        """
        try:
            # Both Memobase and LongTermMemory now use external_user_id
            await self.long_term_memory.add(
                content=content,
                metadata=metadata,
                external_user_id=user_id,
            )
        except Exception as e:
            # Log memory storage error but don't propagate to avoid breaking conversation flow
            observability.observe(
                event_type=observability.ErrorEvents.DATABASE_OPERATION_FAILED,
                level=observability.EventLevel.WARNING,
                data={
                    "error": str(e),
                    "memory_type": type(self.long_term_memory).__name__,
                    "content_length": len(content) if content else 0,
                    "user_id": str(user_id) if user_id else None,
                    "external_user_id": user_id,
                },
                description=f"Failed to add content to long-term memory: {str(e)}",
            )

    async def add_message_to_memory(
        self,
        content: str,
        role: str,
        timestamp: float,
        agent_id: str,
        user_id: Any = None,
        session_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> None:
        """
        Add a message to appropriate memory stores based on configuration.

        This method centralizes all memory operations that were previously split between
        Agent and Overlord classes. It handles adding messages to both buffer memory
        and long-term memory, with special handling for user context in multi-user mode.

        Args:
            content: The message content to store. This is the actual text message.
            role: The role of the message sender (e.g., 'user', 'assistant').
                Used for filtering and context management.
            timestamp: The timestamp of the message as a float (unix timestamp).
                Used for chronological ordering and recency calculations.
            agent_id: The ID of the agent involved in the conversation.
                Used for filtering and attribution.
            user_id: Optional user ID for multi-user support.
                Required for user context enhancement in multi-user mode.
        """

        # Override user_id to "0" for single-user mode (SQLite)
        # This ensures consistent user isolation in single-user deployments
        if user_id is None or not self.is_multi_user:
            user_id = "0"

        # Always add to buffer memory regardless of user context
        if self.buffer_memory_manager:
            metadata = {
                "role": role,
                "timestamp": timestamp,
                "agent_id": agent_id,
                "user_id": str(user_id) if user_id is not None else None,
                "session_id": session_id,
                "request_id": request_id,
            }
            await self.buffer_memory_manager.add_to_buffer_memory(content, metadata, agent_id)

        # NOTE: We do NOT store raw messages in long-term memory
        # Only extracted facts should be in long-term memory
        # Raw messages are stored in buffer memory only

    # ===================================================================
    # DOCUMENT PROCESSING ORCHESTRATION
    # ===================================================================

    async def process_document_upload(
        self,
        attachments: List[Dict[str, Any]],
        user_request: str,
        context: Optional[Dict[str, Any]] = None,
        user_id: Any = None,
    ) -> str:
        """
        Enhanced document processing with full workflow integration.

        This is the main orchestration method that coordinates all document processing
        components through the three phases defined in the implementation plan:

        Document Storage Foundation
        - Parse and chunk documents using DocumentChunkManager
        - Store in enhanced buffer memory with DocumentAwareBufferMemory
        - Index for semantic search with WorkingMemory

        Document User Experience
        - Generate persona-consistent acknowledgments
        - Provide document summaries and error handling

        Document Workflow Integration
        - Create document-enhanced workflows
        - Execute with document context and cross-references
        - Generate final response with proper citations

        Args:
            attachments: List of attachment dictionaries containing:
                - filename: Name of the uploaded file
                - content: File content (text or bytes)
                - content_type: MIME type of the file
                - size: File size in bytes
            user_request: User's request/question about the documents
            context: Optional conversation context
            user_id: Optional user ID for multi-user support

        Returns:
            Final response string with document processing results,
            acknowledgments, and any generated insights or workflow results.
        """
        try:
            # Check if document processing is enabled
            if not self._is_document_processing_available():
                return self._generate_document_unavailable_message()

            # ConversationEvents.DOCUMENT_PROCESSING_STARTED
            #     f"Processing {len(attachments)} document(s) for user request: "
            #     f"{user_request[:100]}..."
            # )

            # Document Storage Foundation.7)
            processed_docs = await self._process_document_storage_phase(
                attachments, user_id, context
            )

            # Document User Experience.8)
            acknowledgment = await self._process_document_experience_phase(
                processed_docs, user_request, context
            )

            # Document Workflow Integration.9)
            to_return = acknowledgment  # default return value
            if self._requires_document_workflow(user_request):
                workflow_result = await self._process_document_workflow_phase(
                    processed_docs, user_request, context
                )

                # Generate final response with citations
                final_response = await self._generate_final_document_response(
                    acknowledgment, workflow_result, processed_docs
                )
                to_return = final_response

            # ConversationEvents.DOCUMENT_PROCESSING_COMPLETED

            # Store processed documents for immediate access by agents
            # Get session_id from context or use default
            session_id = (
                context.get("session_id")
                if context and context.get("session_id")
                else self._default_session_id
            )

            # Initialize session storage if needed
            if session_id not in self._recent_documents_by_session:
                # Check if we need to evict old sessions (LRU)
                if len(self._recent_documents_by_session) >= self._max_sessions:
                    # Find and remove the least recently used session
                    # (session with oldest document timestamp)
                    oldest_session = None
                    oldest_time = float("inf")

                    for sid, docs in self._recent_documents_by_session.items():
                        if docs:
                            latest_doc_time = max(d.get("timestamp", 0) for d in docs)
                            if latest_doc_time < oldest_time:
                                oldest_time = latest_doc_time
                                oldest_session = sid
                        else:
                            # Empty session, remove immediately
                            oldest_session = sid
                            break

                    if oldest_session:
                        del self._recent_documents_by_session[oldest_session]

                self._recent_documents_by_session[session_id] = []

            current_request_docs = []
            for doc in processed_docs:
                if doc.get("content"):  # Only store if we have actual content
                    doc_entry = {
                        "doc_id": doc["doc_id"],
                        "filename": doc["filename"],
                        "content": doc["content"],
                        "modality": doc.get("modality", "text"),
                        "timestamp": time.time(),
                        "user_request": user_request,
                        "request_id": context.get("request_id") if context else None,
                        "session_id": session_id,
                    }
                    current_request_docs.append(doc_entry)
                    self._recent_documents_by_session[session_id].append(doc_entry)

            # Ensure we keep at least all documents from current request
            # If current request has more than max_recent_documents, increase the limit temporarily
            min_docs_to_keep = max(
                self._max_recent_documents_per_session, len(current_request_docs)
            )

            # Keep the most recent documents per session, ensuring all from current request are included
            if len(self._recent_documents_by_session[session_id]) > min_docs_to_keep:
                # Remove oldest documents, but keep at least min_docs_to_keep
                self._recent_documents_by_session[session_id] = self._recent_documents_by_session[
                    session_id
                ][-min_docs_to_keep:]

            return to_return

        except Exception as e:
            observability.observe(
                event_type=observability.ConversationEvents.DOCUMENT_PROCESSING_FAILED,
                level=observability.EventLevel.ERROR,
                data={
                    "error_type": type(e).__name__,
                    "error": str(e),
                    "operation": "document_upload",
                },
                description="Document processing failed during upload phase",
            )
            if self.document_error_handler:
                return await self.document_error_handler.handle_document_error(
                    e, "document_upload", context or {}
                )
            else:
                return f"I encountered an error processing your documents: {str(e)}"

    async def _process_document_storage_phase(
        self,
        attachments: List[Dict[str, Any]],
        user_id: Any,
        context: Optional[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """
        Document Storage Foundation

        Process and store documents with intelligent chunking and indexing.
        Now supports multimodal content through content type detection.
        """
        processed_docs = []

        for attachment in attachments:
            try:
                filename = attachment.get("filename", "unknown")
                content = attachment.get("content", "")
                content_type = attachment.get("content_type", "text/plain")

                # Determine content modality based on content_type
                if content_type.startswith("image/"):
                    # Process image using vision model
                    image_analysis = await self._process_image_content(attachment)
                    # Enhance content with searchable context
                    enhanced_content = (
                        f"Image Analysis of {filename}:\n{image_analysis}\n\n"
                        "[This is an image file containing visual content that has been analyzed. "
                        "The analysis above describes what is visible in the image including objects, "
                        "people, colors, and scenes.]"
                    )
                    chunks = [
                        {
                            "content": enhanced_content,
                            "metadata": {
                                "filename": filename,
                                "modality": "image",
                                "content_type": content_type,
                                "size": len(content),
                                "original_analysis": image_analysis,
                            },
                        }
                    ]

                elif content_type.startswith("audio/"):
                    # Process audio using transcription model
                    audio_analysis = await self._process_audio_content(attachment)
                    chunks = [
                        {
                            "content": audio_analysis,
                            "metadata": {
                                "filename": filename,
                                "modality": "audio",
                                "content_type": content_type,
                                "size": len(content),
                            },
                        }
                    ]

                elif content_type.startswith("video/"):
                    # Process video using video model
                    video_analysis = await self._process_video_content(attachment)
                    chunks = [
                        {
                            "content": video_analysis,
                            "metadata": {
                                "filename": filename,
                                "modality": "video",
                                "content_type": content_type,
                                "size": len(content),
                            },
                        }
                    ]

                else:
                    # Convertible documents go through the sandboxed out-of-process
                    # conversion service (pdf-inspector for PDFs, anydoc for office/
                    # OpenDocument/RTF/EPUB/CSV, MarkItDown for the rest and as
                    # per-file fallback); hostile files are quarantined, never
                    # parsed here.
                    file_ext = os.path.splitext(filename)[1].lower()
                    should_convert = file_ext in ATTACHMENT_CONVERTIBLE_EXTENSIONS

                    if should_convert:
                        conversion = await convert_document_async(
                            content if isinstance(content, bytes) else content.encode(),
                            filename,
                            media_type=content_type,
                        )
                        if conversion.ok:
                            extracted_content = conversion.text
                            # Now chunk the extracted text
                            if self.document_chunker:
                                doc_chunks = await self.document_chunker.chunk_document(
                                    content=extracted_content,
                                    filename=filename,
                                    strategy="adaptive",
                                )
                                # Convert DocumentChunk objects to expected format
                                chunks = [
                                    {"content": chunk.content, "metadata": chunk.metadata}
                                    for chunk in doc_chunks
                                ]
                            else:
                                # Simple chunking of extracted text
                                chunks = [
                                    {
                                        "content": extracted_content,
                                        "metadata": {"filename": filename, "converted": True},
                                    }
                                ]
                        else:
                            # Quarantined (timeout/memory/oversize/parser_error/
                            # encrypted/unsupported). The conversion service already
                            # emitted DOCUMENT_CONVERSION_QUARANTINED; keep the
                            # pre-existing graceful degradation for this call site.
                            quarantine_reason = (
                                conversion.quarantine_reason.value
                                if conversion.quarantine_reason
                                else "unknown"
                            )
                            observability.observe(
                                event_type=observability.ErrorEvents.GENERIC_ERROR,
                                level=observability.EventLevel.WARNING,
                                data={
                                    "service": "document_processing",
                                    "filename": filename,
                                    "file_extension": file_ext,
                                    "quarantine_reason": quarantine_reason,
                                    "error": conversion.detail,
                                    "fallback": "binary_chunking",
                                },
                                description=(
                                    f"Document conversion quarantined for {filename}: "
                                    f"{quarantine_reason}"
                                ),
                            )
                            # Fall back to binary chunking
                            chunks = [{"content": content, "metadata": {"filename": filename}}]
                    else:
                        # Process as text document using existing chunking
                        if self.document_chunker:
                            doc_chunks = await self.document_chunker.chunk_document(
                                content=content, filename=filename, strategy="adaptive"
                            )
                            # Convert DocumentChunk objects to expected format
                            chunks = [
                                {"content": chunk.content, "metadata": chunk.metadata}
                                for chunk in doc_chunks
                            ]
                        else:
                            # Fallback simple chunking
                            # REMOVE - line 4188 (DEBUG runtime trace: file processing)
                            chunks = [{"content": content, "metadata": {"filename": filename}}]

                # Store metadata
                doc_metadata = {
                    "filename": filename,
                    "upload_time": time.time(),
                    "user_id": str(user_id) if user_id is not None else None,
                    "chunk_count": len(chunks),
                    "original_size": len(content),
                }

                if self.document_metadata_store:
                    doc_id = await self.document_metadata_store.store_document_metadata(
                        filename, doc_metadata
                    )
                else:
                    doc_id = f"doc_{int(time.time())}"

                # Store in buffer memory with enhanced metadata
                for i, chunk in enumerate(chunks):
                    # Merge chunk metadata with document metadata
                    chunk_specific_metadata = chunk.get("metadata", {})
                    chunk_metadata = {
                        **doc_metadata,
                        **chunk_specific_metadata,  # Include modality-specific metadata
                        "chunk_index": i,
                        "doc_id": doc_id,
                        "role": "document",
                        "timestamp": time.time(),
                        "searchable": True,  # Mark as searchable content
                    }

                    chunk_content = chunk.get("content", "")

                    await self.add_to_buffer_memory(message=chunk_content, metadata=chunk_metadata)

                # Add to processed docs list with actual content
                processed_docs.append(
                    {
                        "doc_id": doc_id,
                        "filename": filename,
                        "chunks": len(chunks),
                        "metadata": doc_metadata,
                        "content": [
                            chunk.get("content", "") for chunk in chunks
                        ],  # Store actual content
                        "modality": chunk_specific_metadata.get("modality", "text"),
                    }
                )

            except Exception as e:
                observability.observe(
                    event_type=observability.ConversationEvents.DOCUMENT_PROCESSING_FAILED,
                    level=observability.EventLevel.ERROR,
                    data={
                        "filename": attachment.get("filename", "unknown"),
                        "error_type": type(e).__name__,
                        "error": str(e),
                        "operation": "document_storage",
                    },
                    description=f"Failed to process document '{attachment.get('filename', 'unknown')}'",
                )
                continue

        return processed_docs

    async def _process_document_experience_phase(
        self,
        processed_docs: List[Dict[str, Any]],
        user_request: str,
        context: Optional[Dict[str, Any]],
    ) -> str:
        """
        Document User Experience

        Surface the actual processed content (transcriptions, image/video
        analyses, extracted document text) for every modality so the
        downstream agent LLM can ground its response on real content
        rather than a generic "I've processed your files" acknowledgment.

        Originally only audio short-circuited to return its transcription;
        text/PDF/image/video paths fell through to a generic acknowledger
        that produced no usable content for the responder LLM, which then
        flakily asked the user to re-upload their already-processed file.
        We now build a single section per processed doc with a clear
        ``### filename (modality)`` header and the joined chunk content;
        the per-modality processors already prefix their output (e.g.
        ``Video analysis of demo.mov:\\n...``), so we preserve those.
        """
        try:
            sections: List[str] = []
            for doc in processed_docs:
                filename = doc.get("filename", "unknown")
                modality = doc.get("modality", "text")
                raw_chunks = doc.get("content") or []

                # Normalize chunk content to strings; drop empty entries.
                content_pieces: List[str] = []
                for piece in raw_chunks:
                    if isinstance(piece, str):
                        stripped = piece.strip()
                        if stripped:
                            content_pieces.append(stripped)
                    elif isinstance(piece, bytes):
                        try:
                            decoded = piece.decode("utf-8", errors="replace").strip()
                            if decoded:
                                content_pieces.append(decoded)
                        except Exception:
                            continue

                if not content_pieces:
                    continue

                if modality == "audio":
                    # The audio processor returns
                    # ``Audio transcription of {filename}: {text}``.
                    # Strip the ``Audio transcription of <filename>: ``
                    # prefix so the section header carries the filename
                    # and the body is just the transcription.
                    cleaned: List[str] = []
                    for piece in content_pieces:
                        if piece.startswith("Audio transcription of"):
                            parts = piece.split(": ", 1)
                            cleaned.append(parts[1].strip() if len(parts) > 1 else piece)
                        else:
                            cleaned.append(piece)
                    body = " ".join(cleaned).strip()
                    sections.append(f"### {filename} (audio transcription)\n{body}")
                else:
                    body = "\n\n".join(content_pieces).strip()
                    label = {
                        "image": "image analysis",
                        "video": "video analysis",
                    }.get(modality, "document content")
                    sections.append(f"### {filename} ({label})\n{body}")

            if sections:
                return "\n\n".join(sections)

            # No usable content extracted — fall back to a persona-aware
            # or generic acknowledgment so the caller still gets a string.
            if self.document_acknowledger:
                doc_list = [(doc["doc_id"], doc["filename"]) for doc in processed_docs]
                acknowledgment = await self.document_acknowledger.generate_document_acknowledgment(
                    processed_docs=doc_list, user_request=user_request, context=context or {}
                )
            else:
                file_list = [doc["filename"] for doc in processed_docs]
                file_names = ", ".join(file_list)
                acknowledgment = f"I've successfully processed your document(s): {file_names}. "

                if user_request:
                    acknowledgment += f"Now I can help you with: {user_request}"

            return acknowledgment

        except Exception as e:
            observability.observe(
                event_type=observability.ConversationEvents.DOCUMENT_PROCESSING_FAILED,
                level=observability.EventLevel.ERROR,
                data={
                    "error_type": type(e).__name__,
                    "error": str(e),
                    "operation": "document_acknowledgment",
                },
                description="Failed to generate document acknowledgment",
            )
            return (
                "I've processed your documents, though I encountered some issues "
                "with the acknowledgment generation."
            )

    async def _process_document_workflow_phase(
        self,
        processed_docs: List[Dict[str, Any]],
        user_request: str,
        context: Optional[Dict[str, Any]],
    ) -> str:
        """
        Document Workflow Integration

        Create and execute document-enhanced workflows.
        """
        try:
            if self.document_workflow_integrator:
                # Create document-based workflow
                doc_ids = [doc["doc_id"] for doc in processed_docs]
                workflow_result = (
                    await self.document_workflow_integrator.create_document_based_workflow(
                        documents=doc_ids, user_request=user_request, context=context or {}
                    )
                )
                return workflow_result
            else:
                # Fallback: simple memory search and response
                # Search buffer memory for relevant context
                search_results = await self.buffer_memory_manager.search_buffer_memory(
                    query=user_request,
                    k=5,
                    filter_metadata={"role": "document"},  # Search only document chunks
                )
                # Process search results

                if search_results:
                    relevant_content = "\n".join([r["text"] for r in search_results[:3]])
                    return f"Based on the uploaded documents:\n\n{relevant_content}"
                else:
                    # Try without filter to see if documents are in memory at all
                    await self.buffer_memory_manager.search_buffer_memory(query=user_request, k=5)

                    return (
                        "I've processed your documents but couldn't find specific "
                        "information related to your request."
                    )

        except Exception:
            # ConversationEvents.DOCUMENT_PROCESSING_FAILED
            # Document workflow error - logged via observability
            return (
                "I processed your documents but encountered an issue generating "
                "the workflow response."
            )

    async def _generate_final_document_response(
        self, acknowledgment: str, workflow_result: str, processed_docs: List[Dict[str, Any]]
    ) -> str:
        """
        Generate the final response with proper citations and formatting.
        """
        try:
            if self.document_cross_referencer:
                # Add citations to the workflow result
                source_docs = [doc["filename"] for doc in processed_docs]
                cited_response = await self.document_cross_referencer.generate_citation_context(
                    content=workflow_result, document_sources=source_docs
                )
                return f"{acknowledgment}\n\n{cited_response}"
            else:
                # Simple concatenation
                source_list = ", ".join([doc["filename"] for doc in processed_docs])
                return f"{acknowledgment}\n\n{workflow_result}\n\n*Sources: {source_list}*"

        except Exception as e:
            observability.observe(
                event_type=observability.ConversationEvents.DOCUMENT_PROCESSING_FAILED,
                level=observability.EventLevel.ERROR,
                data={
                    "error_type": type(e).__name__,
                    "error": str(e),
                    "operation": "document_workflow",
                },
                description="Failed to integrate documents into workflow",
            )
            return f"{acknowledgment}\n\n{workflow_result}"

    def _is_document_processing_available(self) -> bool:
        """Check if document processing components are available and enabled."""
        return (
            hasattr(self, "document_processing_config")
            and self.document_processing_config
            and self.document_processing_config.is_enabled()
        )

    def _generate_document_unavailable_message(self) -> str:
        """Generate a message when document processing is not available."""
        return (
            "Document processing is not currently enabled in this formation. "
            "To enable document processing, please configure a documents model "
            "in your formation's LLM configuration."
        )

    def _requires_document_workflow(self, user_request: str) -> bool:
        """
        Determine if the user request requires complex workflow processing.

        Simple heuristic to determine if we should use workflow integration
        or just return a basic acknowledgment.

        Args:
            user_request: The user's request text to analyze

        Returns:
            True if the request suggests document analysis/processing is needed
        """
        # Keywords that suggest the user wants to do something with the documents
        WORKFLOW_KEYWORDS = {
            "analyze",
            "summarize",
            "compare",
            "extract",
            "find",
            "search",
            "explain",
            "tell me",
            "what",
            "how",
            "why",
            "research",
            "review",
        }

        user_request_lower = user_request.lower()
        return any(keyword in user_request_lower for keyword in WORKFLOW_KEYWORDS)

    async def _process_image_content(self, attachment: Dict[str, Any]) -> str:
        """
        Process image content using vision-capable LLM.

        Args:
            attachment: File attachment with image content

        Returns:
            Processed image analysis as text
        """
        try:
            # Validate content size (20MB limit)
            content = attachment.get("content", "")
            if isinstance(content, str):
                content_size = len(content.encode("utf-8"))
            else:
                content_size = len(content) if isinstance(content, bytes) else 0

            max_size = 20 * 1024 * 1024  # 20MB
            if content_size > max_size:
                return f"Image {attachment.get('filename')} exceeds the maximum file size limit of 20MB"
            # Get the vision model from capability models
            vision_model_config = None
            if hasattr(self, "_capability_models") and "vision" in self._capability_models:
                vision_model_config = self._capability_models["vision"]

            if vision_model_config:
                # Create LLM instance for vision
                from ...services.llm import LLM

                # Get the model name and API key
                model_name = vision_model_config["model"]
                api_key = vision_model_config.get("api_key")

                # If no specific API key, try to get from global keys
                if not api_key and hasattr(self, "_global_api_keys"):
                    # Extract provider from model name (e.g., "openai/gpt-5.4-mini" -> "openai")
                    provider = model_name.split("/")[0] if "/" in model_name else "openai"
                    api_key = self._global_api_keys.get(provider)

                if not api_key:
                    return f"No API key found for vision model {model_name}"

                # Create vision LLM instance
                vision_llm = LLM(
                    model=model_name, api_key=api_key, **vision_model_config.get("settings", {})
                )
                # Prepare the message with image
                messages = [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "text",
                                "text": (
                                    "Please analyze this image and describe what you see in detail. "
                                    "Include objects, people, colors, scene description, "
                                    "and any text visible in the image."
                                ),
                            },
                            {
                                "type": "image_url",
                                "image_url": {
                                    "url": f"data:{attachment.get('content_type')};base64,{base64.b64encode(attachment.get('content')).decode() if isinstance(attachment.get('content'), bytes) else attachment.get('content')}"  # noqa: E501
                                },
                            },
                        ],
                    }
                ]

                # Call the vision model
                response = await vision_llm.chat(messages)

                if hasattr(response, "content"):
                    return response.content
                else:
                    return str(response)
            else:
                # No vision model available
                return f"Image {attachment.get('filename')} uploaded but vision analysis is not currently available"

        except Exception as e:
            # Error processing image - logged via observability
            return f"Failed to analyze image {attachment.get('filename')}: {str(e)}"

    async def _process_audio_content(self, attachment: Dict[str, Any]) -> str:
        """
        Process audio content using transcription-capable LLM.

        Args:
            attachment: File attachment with audio content

        Returns:
            Processed audio transcription/analysis as text
        """
        try:
            # Validate content size (20MB limit)
            content = attachment.get("content", "")
            if isinstance(content, str):
                content_size = len(content.encode("utf-8"))
            else:
                content_size = len(content) if isinstance(content, bytes) else 0

            max_size = 2 * 1024 * 1024 * 1024  # 2GB
            if content_size > max_size:
                return (
                    f"Audio {attachment.get('filename')} exceeds the maximum file size limit of 2GB"
                )
            # Get the transcription model from capability models
            transcription_model_config = None
            if hasattr(self, "_capability_models") and "audio" in self._capability_models:
                transcription_model_config = self._capability_models["audio"]

            if transcription_model_config:
                # Create LLM instance for transcription
                # Get the model name and API key
                model_name = transcription_model_config["model"]
                api_key = transcription_model_config.get("api_key")

                # If no specific API key, try to get from global keys
                if not api_key and hasattr(self, "_global_api_keys"):
                    # Extract provider from model name (e.g., "openai/whisper-1" -> "openai")
                    provider = model_name.split("/")[0] if "/" in model_name else "openai"
                    api_key = self._global_api_keys.get(provider)

                if not api_key:
                    return f"No API key found for transcription model {model_name}"

                # Create LLM instance for transcription
                transcription_llm = LLM(
                    model=model_name,
                    api_key=api_key,
                    timeout=300.0,  # 5 minutes for large audio processing
                    **transcription_model_config.get("settings", {}),
                )

                # Get the audio content
                audio_content = attachment.get("content")
                filename = attachment.get("filename", "")

                if isinstance(audio_content, str):
                    # If it's base64 encoded, decode it
                    import base64

                    audio_content = base64.b64decode(audio_content)

                # Create a file-like object with proper extension for format detection
                import io

                # Create a BytesIO object and give it a name attribute for format detection
                audio_file = io.BytesIO(audio_content)
                audio_file.name = filename  # This helps onellm detect the format

                # Transcribe the audio
                transcribed_text = await transcription_llm.transcribe(audio_file)

                return f"Audio transcription of {attachment.get('filename')}: {transcribed_text}"
            else:
                # No transcription model available
                return f"Audio {attachment.get('filename')} uploaded but audio transcription is not currently available"

        except Exception as e:
            # Error processing audio - logged via observability
            return f"Failed to transcribe audio {attachment.get('filename')}: {str(e)}"

    def get_document_session_stats(self) -> Dict[str, Dict[str, Any]]:
        """
        Get statistics about document storage by session.

        Returns:
            Dictionary with session statistics
        """
        stats = {}
        current_time = time.time()

        for session_id, docs in self._recent_documents_by_session.items():
            if docs:
                oldest = min(docs, key=lambda x: x.get("timestamp", 0))
                newest = max(docs, key=lambda x: x.get("timestamp", 0))

                stats[session_id] = {
                    "document_count": len(docs),
                    "oldest_document_age": current_time - oldest.get("timestamp", 0),
                    "newest_document_age": current_time - newest.get("timestamp", 0),
                    "total_size": sum(len(str(doc.get("content", ""))) for doc in docs),
                    "modalities": list(set(doc.get("modality", "text") for doc in docs)),
                }

        return stats

    def get_recent_documents(
        self,
        session_id: Optional[str] = None,
        max_age_seconds: int = 300,
        request_id: Optional[str] = None,
        include_all_sessions: bool = False,
    ) -> List[Dict[str, Any]]:
        """
        Get recently uploaded documents for agent context.

        Args:
            session_id: Session ID to get documents for (uses default if None)
            max_age_seconds: Maximum age of documents to return (default 5 minutes)
            request_id: Optional request ID to filter documents from a specific request
            include_all_sessions: If True, returns documents from all sessions (for cross-session analysis)

        Returns:
            List of recent documents with their processed content
        """
        current_time = time.time()
        recent_docs = []

        # Determine which sessions to check
        if include_all_sessions:
            sessions_to_check = list(self._recent_documents_by_session.keys())
        else:
            session_id = session_id or self._default_session_id
            sessions_to_check = (
                [session_id] if session_id in self._recent_documents_by_session else []
            )

        # Collect documents from relevant sessions
        for sid in sessions_to_check:
            for doc in self._recent_documents_by_session.get(sid, []):
                # Check age
                if current_time - doc.get("timestamp", 0) > max_age_seconds:
                    continue

                # Check request_id if specified
                if request_id and doc.get("request_id") != request_id:
                    continue

                recent_docs.append(doc)

        # Sort by timestamp (most recent first)
        recent_docs.sort(key=lambda x: x.get("timestamp", 0), reverse=True)

        return recent_docs

    async def _process_video_content(self, attachment: Dict[str, Any]) -> str:
        """
        Process video content using video-capable LLM.

        Args:
            attachment: File attachment with video content

        Returns:
            Processed video analysis as text
        """
        try:
            # Validate content size (20MB limit)
            content = attachment.get("content", "")
            if isinstance(content, str):
                content_size = len(content.encode("utf-8"))
            else:
                content_size = len(content) if isinstance(content, bytes) else 0

            max_size = 2 * 1024 * 1024 * 1024  # 2GB
            if content_size > max_size:
                return (
                    f"Video {attachment.get('filename')} exceeds the maximum file size limit of 2GB"
                )
            # Get the video model from capability models
            video_model_config = None
            if hasattr(self, "_capability_models") and "video" in self._capability_models:
                video_model_config = self._capability_models["video"]

            if video_model_config:
                # Create LLM instance for video
                # Get the model name and API key
                model_name = video_model_config["model"]
                api_key = video_model_config.get("api_key")

                # If no specific API key, try to get from global keys
                if not api_key and hasattr(self, "_global_api_keys"):
                    # Extract provider from model name
                    provider = model_name.split("/")[0] if "/" in model_name else "openai"
                    api_key = self._global_api_keys.get(provider)

                if not api_key:
                    return f"No API key found for video model {model_name}"

                # Create LLM instance for video processing with extended timeout for large files
                video_llm = LLM(
                    model=model_name,
                    api_key=api_key,
                    timeout=300.0,  # 5 minutes for large video processing
                    **video_model_config.get("settings", {}),
                )

                # Get the video content
                video_content = attachment.get("content")
                filename = attachment.get("filename", "video")

                # Send video to the model - video-capable models (like Gemini) will
                # analyze both visual content and audio tracks automatically

                try:
                    # Prepare the message with video content
                    # Some models may accept video directly, others may need frames
                    messages = [
                        {
                            "role": "user",
                            "content": [
                                {
                                    "type": "text",
                                    "text": (
                                        "Please analyze this video comprehensively. "
                                        "Include details about scenes, actions, people, objects, "
                                        "any text visible, and the overall context of the video. "
                                        "If the video contains audio, please also transcribe any speech "
                                        "and describe important sounds or music."
                                    ),
                                },
                                {
                                    "type": "image_url",  # Some models accept video as image_url
                                    "image_url": {
                                        "url": f"data:{attachment.get('content_type')};base64,{base64.b64encode(video_content).decode() if isinstance(video_content, bytes) else video_content}"  # noqa: E501
                                    },
                                },
                            ],
                        }
                    ]

                    # Try to analyze as video/image
                    response = await video_llm.chat(messages)

                    if hasattr(response, "content"):
                        video_analysis = response.content
                    else:
                        video_analysis = str(response)

                    return f"Video analysis of {filename}:\n{video_analysis}"

                except Exception as e:
                    # If direct video analysis fails, return a more informative message
                    return (
                        f"Video analysis of {filename} failed: {str(e)}\n\n"
                        f"The model {model_name} may not support video input. "
                        f"For video analysis, please use a video-capable model such as "
                        f"Google Gemini (google/gemini-3.6-flash) which can analyze "
                        f"both video content and audio tracks."
                    )
            else:
                # No video model available
                return f"Video {attachment.get('filename')} uploaded but video analysis is not currently available"

        except Exception as e:
            # Error processing video - logged via observability
            return f"Failed to analyze video {attachment.get('filename')}: {str(e)}"

    # ===================================================================
    # ASYNC REQUEST-RESPONSE ORCHESTRATION)
    # ===================================================================

    async def _apply_permission_gate(
        self, user_id: Any, agent_name: Optional[str]
    ) -> Optional[MuxiResponse]:
        """Resolve RBAC permissions once per request and gate agent access.

        When RBAC is active, the request's effective permissions are
        resolved ONCE here from the groups the formation middleware
        attached (carried in the request context by ``Overlord.chat``;
        the LRU combination cache makes this cheap) and stored in the
        request context. Downstream enforcement sites -- agent routing,
        workflow decomposition/execution, SOP matching, and the per-turn
        MCP tool surface -- read that context instead of re-resolving.
        Without a resolver this is a strict no-op.

        Returns:
            A graceful MuxiResponse when the request must be rejected
            (no groups, ``fallback: false`` -- normally caught earlier in
            ``Overlord.chat``) or when the resolved groups grant no
            agents at all, otherwise None to continue normal processing.

        Raises:
            ValueError: When a directly-addressed agent is denied. The
                error type and message are identical to ``get_agent()``'s
                unknown-agent error so a denied agent is indistinguishable
                from a nonexistent one (no information leak).
        """
        from ...services.gbac import enforcement as gbac

        resolver = self._configured_services.get("permission_resolver")
        if resolver is None:
            # Feature inert (RBAC inactive). Nothing can have set
            # permissions in this context, but clear defensively in case
            # the formation was reloaded without groups mid-process.
            gbac.set_current_permissions(None)
            return None
        if user_id is None:
            # Internal/system re-entry (e.g. the recursive
            # _process_sync_chat call with message=original_message).
            # ContextVar mutations are visible within the same coroutine,
            # so clearing here would un-filter the REMAINDER of the outer
            # request. Leave the outer requester's permissions in place
            # and return None -- any non-None return from this gate is
            # treated as a MuxiResponse by the caller.
            return None

        resolved_user = str(user_id)
        try:
            permissions = gbac.resolve_request_permissions(
                resolver,
                gbac.get_request_groups(),
                user_id=resolved_user,
                formation_id=self.formation_id,
                route_class="chat",
            )
        except gbac.RbacRejectedError:
            # Normally unreachable: Overlord.chat() pre-checks and rejects
            # before any processing. Kept for execution paths that enter
            # the orchestrator directly -- same graceful, non-leaking
            # reply as the no-permitted-agents case below (the rejection
            # event was already emitted).
            return MuxiResponse(
                role="assistant",
                content="I'm sorry, but I'm not able to help with that request.",
                metadata={
                    "handled_by": "overlord_direct",
                    "reason": "no_groups",
                    "error_code": "AUTHORIZATION_FAILED",
                },
            )
        gbac.set_current_permissions(permissions)

        # A directly-addressed denied agent behaves exactly like an
        # unknown agent -- same error type and message as get_agent().
        if agent_name and not permissions.is_allowed("agents", agent_name):
            gbac.observe_denied(
                "agents",
                agent_name,
                user_id=resolved_user,
                formation_id=self.formation_id,
                channel="direct_address",
            )
            raise ValueError(f"No agent with ID '{agent_name}' exists")

        # A user whose groups grant no agents at all gets a graceful
        # reply instead of a routing failure (PRD: "registered but
        # inactive" users are allowed in but can reach no resources).
        if not permissions.filter("agents", list(self.agents.keys())):
            gbac.observe_denied(
                "agents",
                "*",
                user_id=resolved_user,
                formation_id=self.formation_id,
                reason="no_permitted_agents",
            )
            return MuxiResponse(
                role="assistant",
                content="I'm sorry, but I'm not able to help with that request.",
                metadata={"handled_by": "overlord_direct", "reason": "no_capabilities"},
            )

        return None

    async def _process_slash_command(
        self,
        message: str,
        user_id: Any,
        session_id: Optional[str],
    ) -> Optional[Union[MuxiResponse, CommandResolution]]:
        """
        Slash-command interception for the chat path (Proactiveness 1+3).

        Inert unless the formation opts in via a 'commands' block (no block
        means no interception at all -- messages starting with '/' flow to
        the LLM unchanged).

        Returns:
            - None: not command-related; continue the normal chat flow
            - MuxiResponse: terminal reply (built-in command execution,
              /setup flow answer, or unknown command) -- no LLM round-trip
            - CommandResolution: an SOP command; the caller rewrites the
              chat message and continues the normal flow
        """
        if self._commands_config is None or not self._commands_config.enabled:
            return None

        from ..builtin_commands import (
            cancel_setup_flow,
            execute_builtin,
            handle_setup_answer,
        )

        parsed_command = parse_slash_command(message)
        if parsed_command is None:
            # While a /setup flow is active, plain replies are flow answers
            # (deterministic; never raises).
            flow_reply = await handle_setup_answer(
                self, user_id, session_id, message, self._commands_config
            )
            if flow_reply is None:
                return None
            return MuxiResponse(
                role="assistant",
                content=flow_reply,
                metadata={
                    "command": "setup",
                    "command_type": "builtin",
                    "command_status": "flow",
                },
            )

        sops = self.sop_system.sops if self._ensure_sop_system() else {}
        resolution = resolve_command(parsed_command, self._commands_config, sops)
        if resolution is None:
            known = sorted(available_commands(self._commands_config, sops))
            observability.observe(
                event_type=observability.ConversationEvents.COMMAND_UNKNOWN,
                level=observability.EventLevel.INFO,
                data={
                    "command": parsed_command.name,
                    "user_id": str(user_id),
                    "available_commands": known,
                },
                description=f"Unknown slash command: /{parsed_command.name}",
            )
            hint = (
                " Available commands: " + ", ".join(f"/{name}" for name in known) if known else ""
            )
            return MuxiResponse(
                role="assistant",
                content=f"Unknown command: /{parsed_command.name}.{hint}",
                metadata={"command": parsed_command.name, "command_status": "unknown"},
            )

        # Any resolved command cancels an in-progress /setup flow (the
        # /setup handler itself starts a fresh one).
        cancel_setup_flow(self, user_id)

        command_type = "builtin" if resolution.builtin is not None else "sop"
        observability.observe(
            event_type=observability.ConversationEvents.COMMAND_MATCHED,
            level=observability.EventLevel.INFO,
            data={
                "command": parsed_command.name,
                "resolved": resolution.name,
                "command_type": command_type,
                "user_id": str(user_id),
                "has_args": bool(parsed_command.args),
            },
            description=f"Slash command /{parsed_command.name} resolved to {command_type} "
            f"'{resolution.name}'",
        )

        if resolution.builtin is not None:
            return await execute_builtin(
                self,
                resolution.builtin,
                parsed_command,
                self._commands_config,
                sops,
                user_id,
                session_id,
            )

        return resolution

    async def chat(
        self,
        message: str,
        agent_name: Optional[str] = None,
        user_id: Any = None,
        session_id: Optional[str] = None,  # Optional session ID for tracking
        request_id: Optional[str] = None,  # Optional request ID for tracing
        use_async: Optional[bool] = None,  # None=intelligent, True=force async, False=force sync
        webhook_url: Optional[str] = None,  # Optional webhook URL
        threshold_seconds: Optional[float] = None,  # Optional threshold override
        stream: Optional[bool] = None,  # None=use config, True=force stream, False=no stream
        files: Optional[List[Dict[str, Any]]] = None,  # Optional file attachments
        bypass_workflow_approval: bool = False,  # Skip workflow approval (useful for triggers/automation)
        is_scheduled_execution: bool = False,  # True when invoked by scheduler firing a job
        model_override: Optional[
            str
        ] = None,  # Request-level model override (alias or provider/model)
        source_channel: Optional[str] = None,  # Channel the message arrived on (last tracking)
        source_context: Optional[
            Dict[str, Any]
        ] = None,  # Addressing context captured from the inbound payload
        route_class: str = "chat",  # Request origin for the middleware payload
        middleware_applied: bool = False,  # Entry point already ran the request middleware
        ui_response: Optional[
            Dict[str, Any]
        ] = None,  # Structured widget reply hint {id, value} (Response Envelope UI)
    ) -> Union[str, Dict[str, Any], AsyncGenerator[str, None]]:
        """
        Enhanced chat with async support for long-running agentic tasks and file attachments.

        This method provides the main chat interface for the overlord with intelligent
        async decision making. For requests that are expected to take a long time,
        it automatically switches to async mode and returns a request ID while
        processing continues in the background with webhook notification upon completion.

        Args:
            message: The user's message/request to process.
            agent_name: Optional specific agent to use. If None, overlord will
                select the most appropriate agent for the message.
            user_id: Optional user ID for multi-user support and context.
            session_id: Optional session ID for conversation grouping.
            request_id: Optional request ID for tracing/correlation. If not provided,
                a new one will be generated automatically.
            use_async: Force async behavior. None=intelligent decision, True=force async,
                False=force sync. When None, uses time estimation to decide.
            webhook_url: Optional webhook URL for completion notification. Defaults
                to formation config if not provided.
            threshold_seconds: Optional threshold override for async decision. Defaults
                to formation config if not provided.
            stream: Optional streaming behavior. None=use formation config, True=force streaming,
                False=disable streaming. Only applies to sync processing.
            files: Optional list of file attachments. Each file should be a dict with:
                - filename: Name of the file
                - content: File content (text or bytes)
                - content_type: MIME type of the file
                - size: File size in bytes
            bypass_workflow_approval: If True, skip manual approval for workflows
                regardless of complexity threshold. Useful for automated triggers
                and scenarios where manual approval doesn't make sense.
            route_class: The request origin carried in the middleware
                payload ("chat", "audiochat", "trigger", "api", and the
                internal origins "heartbeat" / "scheduler" / "delegation").
                Internal callers set theirs so internally-originated
                requests traverse the middleware + RBAC pipeline
                identically.
            middleware_applied: True when the entry point already ran the
                request middleware for this request (e.g. the trigger
                route, which needs the groups for its own permission
                check) -- the pipeline is not run twice.

        Returns:
            For sync processing: str with the agent's response content, or
                AsyncGenerator if streaming
            For async processing: Dict with request_id, status, and processing info
        """
        # Override user_id to "0" for single-user mode (SQLite)
        # This ensures consistent user isolation in single-user deployments
        # Do this EARLY before any other processing
        if not self.is_multi_user:
            user_id = "0"

        # Validate message length before processing
        try:
            self.input_validator.validate_message(message)
        except InputValidationError as e:
            # Return uniform error response for validation failures
            return MuxiResponse(
                role="assistant",
                content=str(e),
                metadata={"error_code": "INPUT_VALIDATION_ERROR", "error_type": "validation"},
            )
        except Exception as e:
            # Log unexpected validation errors but re-raise to avoid hiding bugs
            observability.observe(
                event_type=observability.ErrorEvents.VALIDATION_FAILED,
                level=observability.EventLevel.ERROR,
                data={
                    "error": str(e),
                    "error_type": type(e).__name__,
                    "phase": "chat_message_validation",
                },
                description=f"Unexpected error during message validation: {type(e).__name__}",
            )
            # Re-raise to propagate programming errors (AttributeError, TypeError, etc.)
            raise

        # Validate file uploads if present
        if files:
            try:
                for file_data in files:
                    filename = file_data.get("filename", "unknown")
                    size = file_data.get("size", 0)
                    self.input_validator.validate_file_upload(filename, size)
            except InputValidationError as e:
                # Return uniform error response for validation failures
                return MuxiResponse(
                    role="assistant",
                    content=str(e),
                    metadata={"error_code": "FILE_VALIDATION_ERROR", "error_type": "validation"},
                )
            except Exception as e:
                # Log unexpected validation errors but re-raise to avoid hiding bugs
                observability.observe(
                    event_type=observability.ErrorEvents.VALIDATION_FAILED,
                    level=observability.EventLevel.ERROR,
                    data={
                        "error": str(e),
                        "error_type": type(e).__name__,
                        "phase": "file_upload_validation",
                    },
                    description=f"Unexpected error during file validation: {type(e).__name__}",
                )
                # Re-raise to propagate programming errors (AttributeError, TypeError, etc.)
                raise

        # ===================================================================
        # REQUEST MIDDLEWARE + RBAC PRE-CHECK (request-middleware PRD)
        # ===================================================================
        # The formation middleware -- if declared -- transforms every
        # request payload here: after the caller was authenticated
        # (client-key auth for HTTP; internal origin otherwise) and
        # before ANY processing. This is the only place group
        # memberships can enter the pipeline; internal origins
        # (heartbeat, scheduler) traverse it identically via their
        # route_class. Fail-closed: middleware errors reject the
        # request, and rbac.fallback never applies to them. The
        # middleware receives user_id as the caller sent it, except that
        # an email-shaped id is lowercased first; the runtime keeps the id
        # the middleware returns (or, without a middleware, that id)
        # byte-for-byte: any other identity normalisation is the
        # middleware's job, never the runtime's.
        from ...services import middleware as middleware_service
        from ...services.gbac import enforcement as gbac
        from ...utils.user_resolution import lowercase_email_user_id

        request_middleware = self._configured_services.get("request_middleware")
        if not middleware_applied:
            if user_id is not None:
                user_id = lowercase_email_user_id(str(user_id))
            if request_middleware is not None:
                payload = middleware_service.build_request_payload(
                    user_id=str(user_id) if user_id is not None else "0",
                    message=message,
                    attachments=middleware_service.encode_attachments(files),
                    metadata={
                        "session_id": session_id,
                        "agent_name": agent_name,
                        "source_channel": source_channel,
                        "is_scheduled_execution": is_scheduled_execution,
                    },
                    route_class=route_class,
                )
                # MiddlewareRejectedError propagates: the request is
                # rejected fail-closed (HTTP entry points map it to 403;
                # the error.middleware.failed event was already emitted).
                transformed, groups = await request_middleware.transform(
                    payload, request_id=request_id
                )
                gbac.set_request_groups(groups)
                # Continue processing with the returned payload: identity
                # mapping, message policy, and attachment rewrites all
                # take effect here.
                user_id = transformed["user_id"]
                message = transformed["message"]
                files = middleware_service.decode_attachments(transformed["attachments"]) or None
            else:
                # No middleware declared: make sure no stale groups from a
                # previous request in this context can leak in.
                gbac.set_request_groups(None)
        if user_id is not None:
            user_id = str(user_id)

        # RBAC pre-check: a request that ends up with no groups is
        # rejected (or remapped to the fallback group) BEFORE any
        # processing. The permission gate downstream resolves the same
        # groups again (LRU-cached) to set the request permissions.
        resolver = self._configured_services.get("permission_resolver")
        if resolver is not None and user_id is not None:
            # Raises RbacRejectedError on no groups + fallback: false.
            gbac.resolve_request_permissions(
                resolver,
                gbac.get_request_groups(),
                user_id=user_id,
                formation_id=self.formation_id,
                route_class=route_class,
            )

        # Conversation source tracking (Proactiveness Phase 1): remember the
        # channel this message arrived on so proactive notifications can
        # "reply where they are". No-op without a 'proactive' block; never
        # raises (record_inbound isolates its own failures).
        if source_channel and self.user_channel_store is not None:
            await self.record_inbound_channel(user_id, source_channel, source_context)

        # Slash commands (Proactiveness Phases 1+3): only when the formation
        # opts in via a 'commands' block. Built-in commands, /setup flow
        # answers, and unknown commands return immediately without an LLM
        # round-trip; SOP commands are rewritten and continue through the
        # normal chat flow.
        command_result = await self._process_slash_command(message, user_id, session_id)
        if isinstance(command_result, MuxiResponse):
            return command_result
        if command_result is not None:
            message = command_result.message
            model_override = model_override or command_result.model
            bypass_workflow_approval = bypass_workflow_approval or command_result.bypass_approval

        # Tuning morning-report widget (Self-Improving Formation): a button
        # press on the report's apply/dismiss widget resolves against the
        # tuning service's registered widget id -- session-independent,
        # since the report is formation-global. Anything else falls
        # through to the normal per-session ui_response resolution.
        tuning_result = self._process_tuning_ui_response(ui_response)
        if tuning_result is not None:
            return tuning_result

        # Get webhook URL from formation config if not provided per-request
        if webhook_url is None:
            webhook_url = self.formation_config.get("async", {}).get("webhook_url")

        # Async without webhook is valid -- clients can poll GET /requests/{id}

        # Handle streaming conflict: async mode takes precedence over streaming
        # When both async and streaming are requested, ignore streaming
        if use_async and stream:
            observability.observe(
                event_type=observability.ConversationEvents.REQUEST_MODE_RESOLVED,
                level=observability.EventLevel.INFO,
                data={
                    "requested_async": True,
                    "requested_stream": True,
                    "resolved_async": True,
                    "resolved_stream": False,
                    "resolution_reason": "async_streaming_conflict",
                },
                description="Resolved async+streaming conflict: async mode takes precedence, streaming disabled",
            )
            stream = False  # Disable streaming when async is active

        # Generate session_id if not provided (ensures conversation continuity)
        if not session_id:
            from ...utils.id_generator import generate_nanoid

            session_id = f"sess_{generate_nanoid()}"

        return await self.chat_orchestrator.chat(
            message=message,
            agent_name=agent_name,
            user_id=user_id,
            session_id=session_id,
            request_id=request_id,
            use_async=use_async,
            webhook_url=webhook_url,
            threshold_seconds=threshold_seconds,
            stream=stream,
            files=files,
            bypass_workflow_approval=bypass_workflow_approval,
            is_scheduled_execution=is_scheduled_execution,
            model_override=model_override,
            ui_response=ui_response,
        )

    async def audiochat(
        self,
        files: List[Dict[str, Any]],  # Required audio files
        agent_name: Optional[str] = None,
        user_id: Any = None,
        session_id: Optional[str] = None,
        use_async: Optional[bool] = None,
        webhook_url: Optional[str] = None,
        threshold_seconds: Optional[float] = None,
        stream: Optional[bool] = None,
    ) -> Union[str, Dict[str, Any], AsyncGenerator[str, None]]:
        """
        Process audio files (voice notes) as primary conversation input.

        Transcribes audio first, then uses the transcription as the user's message.
        Designed for voice note interactions (WhatsApp, Telegram, etc.) where
        the audio IS the user's message, not an attachment to analyze.

        For file attachments with a text prompt, use chat() with files parameter instead.

        Args:
            files: List of audio files to transcribe. Required.
                Each file should be a dict with filename, content, content_type, size.
                Only audio/* MIME types are accepted.
            agent_name: Optional specific agent to use.
            user_id: Optional user ID for multi-user support.
            session_id: Optional session ID for conversation tracking.
            use_async: Optional async behavior control.
            webhook_url: Optional webhook URL for async completion.
            threshold_seconds: Optional threshold for async decision.
            stream: Optional streaming behavior control.

        Returns:
            Same as chat() - response content, async dict, or stream generator.

        Example:
            # Handle WhatsApp voice note
            response = await overlord.audiochat(
                files=[voice_file_dict],
                user_id="whatsapp_user_123"
            )
        """
        # Validate files parameter
        if not files:
            raise ValueError("files parameter is required for audiochat()")

        # Validate all files are audio
        for file_data in files:
            content_type = file_data.get("content_type", file_data.get("mime_type", ""))
            if not content_type.startswith("audio/"):
                raise ValueError(
                    f"Only audio files are accepted. Got: {content_type}. "
                    "For video or other files, use chat() with the files parameter."
                )

        # Emit progress event for audio transcription
        from ...services import streaming

        streaming.stream(
            "progress",
            "Transcribing audio...",
            stage="audio_transcription",
            file_count=len(files),
            skip_rephrase=True,
        )

        # Transcribe audio and use transcription as the message
        transcribed_text = ""
        for file_data in files:
            content_type = file_data.get("content_type", file_data.get("mime_type", ""))
            if content_type.startswith("audio/"):
                try:
                    result = await self._process_audio_content(file_data)
                    # Extract just the transcription text (remove prefix if present)
                    if result.startswith("Audio transcription of"):
                        # Format: "Audio transcription of filename.mp3: actual text"
                        parts = result.split(": ", 1)
                        if len(parts) > 1:
                            transcribed_text += parts[1] + " "
                        else:
                            transcribed_text += result + " "
                    else:
                        transcribed_text += result + " "
                except Exception as e:
                    observability.observe(
                        event_type=observability.ErrorEvents.INTERNAL_ERROR,
                        level=observability.EventLevel.ERROR,
                        data={"error": str(e), "filename": file_data.get("filename")},
                        description=f"Audio transcription failed: {e}",
                    )

        transcribed_text = transcribed_text.strip()

        # If transcription is empty, return helpful message
        if not transcribed_text:
            return MuxiResponse(
                role="assistant",
                content="I couldn't detect any speech in the audio. Could you please try again or send a text message?",
                metadata={"error": "empty_transcription"},
            )

        # Use transcription as the message - no files needed
        return await self.chat(
            message=transcribed_text,
            agent_name=agent_name,
            user_id=user_id,
            session_id=session_id,
            use_async=use_async,
            webhook_url=webhook_url,
            threshold_seconds=threshold_seconds,
            stream=stream,
            route_class="audiochat",
        )

    async def _execute_async_request(
        self,
        request_id: str,
        message: str,
        agent_name: Optional[str],
        user_id: Any,
        session_id: Optional[str] = None,
        original_message: Optional[str] = None,
        is_scheduled_execution: bool = False,
    ) -> None:
        """
        Execute async request in background.

        This method runs the actual chat processing in the background for async requests,
        updating the request tracker with progress and delivering webhook notifications
        upon completion or failure.

        ``original_message`` carries the bare user text alongside the
        marker-formatted ``message``. Used so downstream observability
        emits log the user's actual request rather than the wrapper.
        """

        observability.observe(
            event_type=observability.ConversationEvents.ASYNC_PROCESSING_STARTED,
            level=observability.EventLevel.INFO,
            data={
                "request_id": request_id,
                "message_length": len(message),
                "agent_name": agent_name,
                "user_id": str(user_id) if user_id else None,
                "session_id": session_id,
            },
            description=f"Starting async processing for request {request_id}",
        )

        try:
            start_time = time.time()

            # Legacy clarification check removed - now handled by UnifiedClarificationSystem
            clarification_result = None

            if clarification_result:
                clarification_question, clarification_request_id = clarification_result

                # Update request state with clarification info
                request_state = await self.request_tracker.get_request(request_id)
                if request_state:
                    request_state.clarification_question = clarification_question
                    request_state.clarification_request_id = clarification_request_id
                    request_state.original_message = message

                await self.request_tracker.update_request(
                    request_id, RequestStatus.AWAITING_CLARIFICATION
                )

                # Send clarification question via webhook
                webhook_url = await self._get_webhook_url_for_request(request_id)
                if webhook_url:
                    # Store clarification question in buffer memory before sending webhook
                    try:
                        await self.add_message_to_memory(
                            content=clarification_question,
                            role="assistant",
                            timestamp=time.time(),
                            agent_id="overlord",
                            user_id=user_id,
                            session_id=session_id,
                            request_id=request_id,
                        )
                    except Exception as e:
                        # Log but don't fail on memory storage error
                        print(f"Failed to store clarification question in buffer memory: {e}")

                    success = await self.webhook_manager.deliver_clarification(
                        webhook_url=webhook_url,
                        request_id=request_id,
                        clarification_question=clarification_question,
                        clarification_request_id=clarification_request_id,
                        original_message=message,
                        user_id=user_id,
                    )
                    if success:
                        # ConversationEvents.CLARIFICATION_REQUEST_SENT
                        #   f"Request {request_id}: Clarification question sent via webhook"
                        # )
                        return  # Exit early, wait for clarification response
                    else:
                        # ConversationEvents.CLARIFICATION_FAILED
                        #     f"Request {request_id}: Failed to send clarification via webhook"
                        # )
                        # Fall back to regular processing
                        await self.request_tracker.update_request(
                            request_id, RequestStatus.PROCESSING
                        )
                else:
                    # ConversationEvents.CLARIFICATION_FAILED
                    #     f"Request {request_id}: No webhook URL for clarification, "
                    #     "proceeding with regular processing"
                    # )
                    # No webhook available, proceed with regular processing
                    await self.request_tracker.update_request(request_id, RequestStatus.PROCESSING)

            # Get webhook URL for the request
            webhook_url = await self._get_webhook_url_for_request(request_id)

            # Process using existing sync infrastructure
            result = await self._process_sync_chat(
                message,
                agent_name,
                user_id,
                session_id=session_id,
                request_id=request_id,
                use_async=True,
                webhook_url=webhook_url,
                original_message=original_message,
                is_scheduled_execution=is_scheduled_execution,
            )
            processing_time = time.time() - start_time

            # Extract result content
            result_content = result.content if hasattr(result, "content") else str(result)

            # Store assistant response in buffer memory (fire-and-forget)
            try:
                await self.add_message_to_memory(
                    content=result_content,
                    role="assistant",
                    timestamp=time.time(),
                    agent_id=agent_name or "overlord",
                    user_id=user_id,
                    session_id=session_id,
                    request_id=request_id,
                )
                observability.observe(
                    event_type=observability.ConversationEvents.MEMORY_WORKING_UPDATED,
                    level=observability.EventLevel.DEBUG,
                    data={
                        "request_id": request_id,
                        "role": "assistant",
                        "async_response": True,
                    },
                    description=f"Stored async response in buffer memory for request {request_id}",
                )
            except Exception as e:
                # Log error but don't fail the async request
                observability.observe(
                    event_type=observability.ConversationEvents.MEMORY_WORKING_UPDATE_FAILED,
                    level=observability.EventLevel.WARNING,
                    data={
                        "request_id": request_id,
                        "error": str(e),
                        "role": "assistant",
                    },
                    description=f"Failed to store async response in buffer memory: {e}",
                )

            await self.request_tracker.update_request(
                request_id, RequestStatus.COMPLETED, result=result_content
            )

            # Emit async processing completed event
            observability.observe(
                event_type=observability.ConversationEvents.ASYNC_PROCESSING_COMPLETED,
                level=observability.EventLevel.INFO,
                data={
                    "request_id": request_id,
                    "processing_time": processing_time,
                    "result_size": len(str(result_content)),
                },
                description=f"Request {request_id}: Completed async processing in {processing_time:.2f}s",
            )

            # Emit REQUEST_COMPLETED event for async requests
            # This is needed because the track_request context manager doesn't emit it for async
            observability.observe(
                event_type=observability.ConversationEvents.REQUEST_COMPLETED,
                level=observability.EventLevel.INFO,
                data={
                    "request_id": request_id,
                    "duration_ms": int(processing_time * 1000),
                    "session_id": session_id,
                    "user_id": str(user_id) if user_id else None,
                },
                description=f"Request {request_id} completed in {int(processing_time * 1000)}ms",
            )

            # Send webhook notification if URL is configured
            # Check if this is a scheduled job completion (wrap in try-except to prevent errors)
            try:
                if (
                    getattr(self, "scheduler_service", None)
                    and session_id
                    and session_id.startswith("job_")
                ):
                    # This is a scheduled job - handle completion through scheduler
                    handled = await self.scheduler_service.complete_job_from_webhook(
                        session_id, success=True, result=result_content, error=None
                    )
                    if handled:
                        return  # Don't send normal webhook for scheduled jobs
            except Exception as scheduler_completion_error:
                # If scheduler handling fails, log and continue with normal
                # webhook delivery — but make the failure visible. Silently
                # swallowing was how the original ``self._scheduler`` typo
                # hid for so long.
                observability.observe(
                    event_type=observability.ErrorEvents.INTERNAL_ERROR,
                    level=observability.EventLevel.WARNING,
                    data={
                        "request_id": request_id,
                        "session_id": session_id,
                        "error": str(scheduler_completion_error),
                        "error_type": type(scheduler_completion_error).__name__,
                        "operation": "scheduler_complete_job_from_webhook_success",
                    },
                    description=(
                        "Scheduler completion (success path) raised; "
                        "falling back to normal webhook delivery: "
                        f"{scheduler_completion_error}"
                    ),
                )

            webhook_url = await self._get_webhook_url_for_request(request_id)
            if webhook_url:
                observability.observe(
                    event_type=observability.ConversationEvents.WEBHOOK_DELIVERY_STARTED,
                    level=observability.EventLevel.INFO,
                    data={
                        "request_id": request_id,
                        "webhook_url": webhook_url,
                        "payload_size_bytes": len(str(result_content)),
                        "processing_time_ms": processing_time * 1000 if processing_time else None,
                        "attempt_number": 1,
                    },
                    description=f"Starting webhook delivery attempt for request {request_id}",
                )

                success = await self.webhook_manager.deliver_completion(
                    webhook_url=webhook_url,
                    request_id=request_id,
                    result=result_content,
                    processing_time=processing_time,
                    processing_mode="async",  # indicate this was async processing
                    user_id=user_id,  # include user identifier
                    formation_id=self.formation_id,  # include formation identifier
                )

                if success:
                    observability.observe(
                        event_type=observability.ConversationEvents.WEBHOOK_SENT,
                        level=observability.EventLevel.INFO,
                        data={
                            "request_id": request_id,
                            "webhook_url": webhook_url,
                            "delivered": True,
                        },
                        description=f"Webhook delivered successfully for request {request_id}",
                    )
                else:
                    observability.observe(
                        event_type=observability.ConversationEvents.WEBHOOK_FAILED,
                        level=observability.EventLevel.ERROR,
                        data={
                            "request_id": request_id,
                            "webhook_url": webhook_url,
                        },
                        description=f"Webhook delivery failed for request {request_id}",
                    )
            else:
                observability.observe(
                    event_type=observability.ConversationEvents.WEBHOOK_FAILED,
                    level=observability.EventLevel.WARNING,
                    data={"request_id": request_id},
                    description=f"Request {request_id}: No webhook URL configured, skipping notification",
                )

        except Exception as e:
            import traceback

            tb = traceback.extract_tb(e.__traceback__)
            last_frame = tb[-1] if tb else None

            observability.observe(
                event_type=observability.ErrorEvents.INTERNAL_ERROR,
                level=observability.EventLevel.ERROR,
                data={
                    "request_id": request_id,
                    "error_type": type(e).__name__,
                    "error_message": str(e),
                    "traceback": self._safe_format_traceback(),
                    "error_line": last_frame.lineno if last_frame else None,
                    "error_file": last_frame.filename if last_frame else None,
                    "processing_mode": "async",
                },
                description=f"Error in async request {request_id}: {type(e).__name__}: {str(e)}",
            )

            await self.request_tracker.update_request(
                request_id, RequestStatus.FAILED, error=str(e)
            )

            # Check if this is a scheduled job failure (wrap in try-except to prevent secondary errors)
            try:
                if (
                    getattr(self, "scheduler_service", None)
                    and session_id
                    and session_id.startswith("job_")
                ):
                    # This is a scheduled job - handle failure through scheduler
                    formatted_error = await self._apply_persona(
                        f"An error occurred: {str(e)}", message, session_id=session_id
                    )
                    handled = await self.scheduler_service.complete_job_from_webhook(
                        session_id, success=False, result=None, error=formatted_error
                    )
                    if handled:
                        return  # Don't send normal webhook for scheduled jobs
            except Exception as scheduler_completion_error:
                # If scheduler handling fails, log and continue with normal
                # webhook delivery — but make the failure visible.
                observability.observe(
                    event_type=observability.ErrorEvents.INTERNAL_ERROR,
                    level=observability.EventLevel.WARNING,
                    data={
                        "request_id": request_id,
                        "session_id": session_id,
                        "error": str(scheduler_completion_error),
                        "error_type": type(scheduler_completion_error).__name__,
                        "operation": "scheduler_complete_job_from_webhook_failure",
                    },
                    description=(
                        "Scheduler completion (failure path) raised; "
                        "falling back to normal webhook delivery: "
                        f"{scheduler_completion_error}"
                    ),
                )

            # Send failure webhook if URL is configured
            # NOTE: Must get webhook URL BEFORE removing request from tracker
            webhook_url = await self._get_webhook_url_for_request(request_id)
            if webhook_url:
                # Apply persona to format the error message
                formatted_error = await self._apply_persona(
                    f"An error occurred: {str(e)}", message, session_id=session_id
                )

                await self.webhook_manager.deliver_completion(
                    webhook_url=webhook_url,
                    request_id=request_id,
                    error=formatted_error,
                    processing_mode="async",  # indicate this was async processing
                    user_id=user_id,  # include user identifier
                    formation_id=self.formation_id,  # include formation identifier
                )
                # ConversationEvents.WEBHOOK_DELIVERED + ConversationEvents.RESPONSE_DELIVERED
            else:
                observability.observe(
                    event_type=observability.ConversationEvents.WEBHOOK_FAILED,
                    level=observability.EventLevel.ERROR,
                    data={"request_id": request_id},
                    description=f"Webhook delivery failed for async request {request_id}",
                )

        finally:
            # Keep completed requests in tracker for status checking
            # NOTE: Requests can be manually cleaned up later if needed via separate API
            # await self.request_tracker.remove_request(request_id)

            # Always remove from async requests set when the method completes
            # This ensures cleanup happens regardless of success or failure
            if hasattr(self, "observability_manager") and hasattr(
                self.observability_manager, "_async_requests"
            ):
                self.observability_manager._async_requests.discard(request_id)

    async def _should_skip_clarification(self, message: str) -> bool:
        """
        Determine if clarification should be skipped for the given message.

        This method checks if the message is a workflow task or uses the
        clarification analyzer to determine if the request is clear enough
        to proceed without clarification.

        Args:
            message: The message to analyze

        Returns:
            True if clarification should be skipped, False otherwise
        """
        # Skip clarification for workflow tasks (tasks from decomposed workflows)
        if message and message.startswith("## Task:"):
            return True

        # For all other messages, let the UnifiedClarificationSystem decide
        # This ensures multilingual support and avoids pattern matching
        return False

    async def _get_pending_clarification(self, session_id: str) -> Optional[Dict[str, Any]]:
        """
        Get pending clarification from buffer memory KV store.

        Args:
            session_id: The session ID to look up

        Returns:
            The pending clarification data if found, None otherwise
        """
        if not session_id or not self.buffer_memory:
            return None

        try:
            result = await self.buffer_memory.kv_get(
                key=session_id, namespace=self.pending_clarification_namespace
            )
            return result
        except Exception as e:
            observability.observe(
                event_type=observability.ErrorEvents.MEMORY_RETRIEVAL_FAILED,
                level=observability.EventLevel.WARNING,
                data={
                    "error": str(e),
                    "session_id": session_id,
                    "namespace": self.pending_clarification_namespace,
                },
                description=f"Failed to get pending clarification from buffer memory: {e}",
            )
            return None

    def _set_pending_clarification(self, session_id: str, data: Dict[str, Any]) -> None:
        """
        Store pending clarification in buffer memory KV store.
        Fire-and-forget for performance - no await needed.

        Args:
            session_id: The session ID to store under
            data: The clarification data to store
        """
        if not session_id or not self.buffer_memory:
            return

        # Fire-and-forget for performance - use tracked task for error handling
        self._create_tracked_task(
            self.buffer_memory.kv_set(
                key=session_id,
                value=data,
                ttl=None,  # No TTL - let FIFO handle cleanup
                namespace=self.pending_clarification_namespace,
            ),
            name=f"set_pending_clarification_{session_id}",
        )

    async def _set_pending_clarification_sync(self, session_id: str, data: Dict[str, Any]) -> None:
        """
        Store pending clarification synchronously (awaited).
        Use when the caller needs to guarantee the write completes before returning.
        """
        if not session_id or self.buffer_memory is None:
            return
        try:
            await self.buffer_memory.kv_set(
                key=session_id,
                value=data,
                ttl=None,
                namespace=self.pending_clarification_namespace,
            )
        except Exception:
            pass

    def _delete_pending_clarification(self, session_id: str) -> None:
        """
        Delete pending clarification from buffer memory KV store.
        Fire-and-forget for performance - no await needed.

        Args:
            session_id: The session ID to delete
        """
        if not session_id or not self.buffer_memory:
            return

        # Fire-and-forget for performance - use ensure_future with proper error handling
        try:
            task = asyncio.ensure_future(
                self.buffer_memory.kv_delete(
                    key=session_id, namespace=self.pending_clarification_namespace
                )
            )
            # Add done callback to catch any errors silently
            task.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)
        except RuntimeError:
            # No event loop running - this is fine for fire-and-forget
            pass

    async def _delete_pending_clarification_sync(self, session_id: str) -> None:
        """
        Delete pending clarification synchronously (awaited).
        Use when the caller needs to guarantee deletion before continuing.
        """
        if not session_id or self.buffer_memory is None:
            return
        try:
            await self.buffer_memory.kv_delete(
                key=session_id, namespace=self.pending_clarification_namespace
            )
        except Exception:
            pass

    async def _cache_selected_credential(
        self, service_name: str, selected_account: str, user_id: str
    ) -> bool:
        """
        Cache a selected credential in the MCP service so subsequent requests
        use it without re-triggering credential selection.

        Returns True if cached successfully.
        """
        try:
            mcp_svc = MCPService.get_instance()
            if not mcp_svc or not self.credential_resolver:
                return False

            server_ids = await mcp_svc.list_servers()
            matching_server = None
            for sid_c in server_ids:
                if service_name.lower() in sid_c.lower():
                    matching_server = sid_c
                    break
            if not matching_server:
                return False

            # Resolve the selected account's credential data from the database.
            # Callers may pass the server id (e.g. "github-mcp") while
            # credentials are stored under the bare service name ("github") —
            # try both.
            resolved = await self.credential_resolver.resolve(user_id, service_name)
            if not resolved:
                normalized_service = service_name.replace("mcp", "").strip("-").strip()
                if normalized_service and normalized_service != service_name:
                    resolved = await self.credential_resolver.resolve(user_id, normalized_service)
            cred_data = None
            if isinstance(resolved, list):
                for cred_entry in resolved:
                    if (
                        isinstance(cred_entry, dict)
                        and cred_entry.get("name", "").lower() == selected_account.lower()
                    ):
                        cred_data = cred_entry.get("credentials")
                        break
            if not cred_data:
                return False

            if matching_server not in mcp_svc.user_credentials:
                mcp_svc.user_credentials[matching_server] = {}

            # Get the stored auth template from the MCP server config
            stored_creds = None
            if matching_server in mcp_svc.server_configs:
                stored_creds = mcp_svc.server_configs[matching_server].get("stored_credentials")

            if stored_creds:
                resolved_auth = mcp_svc._replace_credential_in_auth(stored_creds, cred_data)
                mcp_svc.user_credentials[matching_server][user_id] = resolved_auth
            else:
                # Fallback: assume bearer token
                token = (
                    cred_data if isinstance(cred_data, str) else cred_data.get("token", cred_data)
                )
                mcp_svc.user_credentials[matching_server][user_id] = {
                    "type": "bearer",
                    "token": token,
                }
            return True
        except Exception:
            return False

    # ===================================================================
    # RESPONSE ENVELOPE UI AFFORDANCES (Response Envelope UI PRD, P1)
    # ===================================================================

    def _attach_ui(self, response, widgets, producer: str):
        """
        Clamp and attach UI widgets to a response envelope, emitting one
        ``ui.emitted`` event per widget (type, producer).

        Widgets are built by runtime producers via ``datatypes.ui``
        builders — never from free-form LLM output — so this is the
        single choke point where affordances enter the envelope.

        Returns the clamped widget list (or None when nothing attaches).
        """
        from ...datatypes.ui import clamp_ui

        clamped = clamp_ui([w for w in (widgets or []) if w])
        if not clamped:
            return None

        response.ui = clamped
        for widget in clamped:
            observability.observe(
                event_type=observability.ConversationEvents.UI_EMITTED,
                level=observability.EventLevel.INFO,
                data={
                    "type": widget.get("type"),
                    "producer": producer,
                    "widget_id": widget.get("id"),
                },
                description=f"UI widget '{widget.get('type')}' emitted by {producer}",
            )
        return clamped

    def _declared_portal_link(self, service: Optional[str]):
        """
        Build an ``action_link`` widget from the formation-declared
        ``links:`` map (provenance: formation config).

        Looks up ``links.<service>`` first, then the generic
        ``links.credential_portal`` fallback. Returns None when the
        formation declares no matching link — the text fallback is
        always complete without the widget.
        """
        from ...datatypes.ui import UIProvenance, build_action_link_widget

        links = (
            self.formation_config.get("links", {})
            if getattr(self, "formation_config", None)
            else {}
        )
        if not isinstance(links, dict):
            return None

        entry = None
        if service and isinstance(links.get(service), dict):
            entry = links[service]
        elif isinstance(links.get("credential_portal"), dict):
            entry = links["credential_portal"]
        if not entry:
            return None

        service_display = (service or "account").capitalize()
        if service == "github":
            service_display = "GitHub"

        return build_action_link_widget(
            label=entry.get("label") or f"Connect {service_display}",
            url=entry.get("url"),
            hint=entry.get("hint"),
            source=UIProvenance.FORMATION_CONFIG,
        )

    def _process_tuning_ui_response(
        self, ui_response: Optional[Dict[str, Any]]
    ) -> Optional["MuxiResponse"]:
        """
        Resolve an inbound ``ui_response`` against the tuning morning
        report's apply/dismiss widget, when one is outstanding.

        Returns a terminal MuxiResponse when the hint matches the
        registered widget (the pending suggestion is applied or
        dismissed), or None so the hint falls through to the normal
        per-session clarification resolution. Never raises: a failed
        apply becomes a friendly error reply.
        """
        if not ui_response:
            return None
        tuning_service = getattr(self, "tuning_service", None)
        pending_widget = getattr(tuning_service, "pending_widget", None)
        if not pending_widget:
            return None

        from ...datatypes.ui import resolve_ui_response

        pinned_value = resolve_ui_response(
            ui_response, pending_widget.get("ui_id"), pending_widget.get("ui_options")
        )
        if pinned_value not in ("apply", "dismiss"):
            return None

        observability.observe(
            event_type=observability.ConversationEvents.UI_RESPONSE_RECEIVED,
            level=observability.EventLevel.INFO,
            data={
                "type": "options",
                "matched": True,
                "widget_id": ui_response.get("id"),
                "producer": "tuning",
            },
            description="ui_response hint matched the tuning report widget",
        )
        try:
            if pinned_value == "apply":
                result = tuning_service.apply_pending()
                content = (
                    "Applied the suggested MUXI.md revision "
                    f"({result['learnings_activated']} learning(s) now under observation)."
                )
            else:
                result = tuning_service.dismiss_pending()
                content = (
                    "Dismissed the suggested MUXI.md revision "
                    f"({result['learnings_dismissed']} learning(s) will not be re-proposed)."
                )
        except (ValueError, OSError) as e:
            content = f"Could not {pinned_value} the suggestion: {e}"
        return MuxiResponse(role="assistant", content=content, metadata={"producer": "tuning"})

    async def _resolve_ui_response_hint(
        self, ui_response: Optional[Dict[str, Any]], session_id: Optional[str]
    ) -> Optional[str]:
        """
        Resolve an inbound ``ui_response`` hint against the widget the
        pending clarification for this conversation produced.

        Deterministic pinning applies ONLY to clarification-produced
        options widgets: a matching id + offered value pins the
        selection without re-interpretation. Unknown/stale ids are
        ignored — the message stands alone. Emits ``ui.response.received``
        (type, matched) either way. Stateless: the id resolves against
        the conversation's pending-clarification record, never a
        server-side widget store.
        """
        if not ui_response:
            return None

        from ...datatypes.ui import resolve_ui_response

        pending = await self._get_pending_clarification(session_id) if session_id else None
        pinned_value = resolve_ui_response(
            ui_response,
            (pending or {}).get("ui_id"),
            (pending or {}).get("ui_options"),
        )

        observability.observe(
            event_type=observability.ConversationEvents.UI_RESPONSE_RECEIVED,
            level=observability.EventLevel.INFO,
            data={
                "type": "options",
                "matched": pinned_value is not None,
                "widget_id": ui_response.get("id"),
                "session_id": session_id,
            },
            description=(
                "ui_response hint "
                + (
                    "matched pending clarification widget"
                    if pinned_value
                    else "ignored (unknown/stale id)"
                )
            ),
        )
        return pinned_value

    async def _process_sync_chat(
        self,
        message: str,
        agent_name: Optional[str],
        user_id: Any,
        session_id: Optional[str] = None,
        request_id: Optional[str] = None,
        skip_clarification: bool = False,
        use_async: Optional[bool] = None,
        webhook_url: Optional[str] = None,
        bypass_workflow_approval: bool = False,
        clean_chat_context: Optional[Dict[str, Any]] = None,
        original_message: Optional[str] = None,
        is_scheduled_execution: bool = False,
        ui_response: Optional[Dict[str, Any]] = None,
    ) -> MuxiResponse:
        """
        Process chat synchronously using existing infrastructure.

        This method handles the actual chat processing using the existing overlord
        infrastructure for agent selection and message processing. It maintains
        compatibility with the current system while providing a clean interface
        for both sync and async execution paths.

        The ``clean_chat_context`` bundle (when present) is forwarded
        verbatim to ``agent.process_message`` so the agent can build a
        proper role-turn LLM message list from buffer memory instead
        of accumulating marker-formatted enhanced blobs into
        ``self._messages``. See
        ``ChatOrchestrator._build_clean_chat_context`` for the bundle
        shape and rationale.

        ``original_message`` carries the raw user request alongside
        ``message`` (which is the marker-formatted enhanced blob). It
        is used directly for observability emits and for any analyzer
        path that needs the bare user text — replacing the
        re-parse-the-wrapper pattern that used to be repeated across
        this function. Recursive callers that already have the bare
        text (clarification re-entries) pass it through unchanged.
        ``ChatOrchestrator._enhance_message_with_context`` returns
        ``EnhancedMessage(original, enhanced)`` and the orchestrator
        threads both fields here.

        ENHANCED: Now detects and handles agent clarification requests.
        """
        # Track processing time
        start_time = time.time()

        # Single source of truth for the bare user request. Every
        # downstream observability emit and analyzer hop that wants
        # "what did the user actually say?" reads this value instead
        # of regex-extracting it back out of the marker wrapper. When
        # ``original_message`` was not supplied (legacy internal callers
        # that pass already-bare text as ``message``), the input is
        # already the raw text — this is also true for clarification
        # recursive re-entries below where ``message=original_message``.
        actual_message: str = original_message if original_message is not None else message

        # Check for cancellation at start of sync processing
        if request_id and self.request_tracker.is_cancelled(request_id):
            await self.request_tracker.clear_cancelled(request_id)
            raise RequestCancelledException(request_id)

        # Resolve any inbound ui_response hint against the pending
        # clarification's options widget (Response Envelope UI). A match
        # pins the selection deterministically; unknown/stale ids are
        # ignored and the message stands alone.
        pinned_ui_value = await self._resolve_ui_response_hint(ui_response, session_id)

        # ===================================================================
        # GBAC PERMISSION GATE (Phase 3)
        # ===================================================================
        # Resolve the requesting user's permissions once per request and
        # stash them in the request context for every downstream
        # enforcement site (routing, workflow, SOP matching, MCP tool
        # surface). This runs inside the sync/streaming/async execution
        # task so streaming requests emit proper events. Strict no-op for
        # formations without a groups/ directory. A directly-addressed
        # denied agent raises the same ValueError as an unknown agent.
        gate_response = await self._apply_permission_gate(user_id, agent_name)
        if gate_response is not None:
            # No permitted agents ("registered but inactive"): graceful
            # reply, mirroring the fast-path completion behavior.
            streaming.stream(
                "completed",
                gate_response.content,
                status="success",
                processing_time_ms=int((time.time() - start_time) * 1000),
            )
            return gate_response

        # ===================================================================
        # EARLY LLM HEALTH CHECK
        # ===================================================================
        # If the circuit breaker is open for the primary text model, every LLM
        # call (actionability, routing, clarification, planning) will fail
        # instantly, producing a cascade of silent fallbacks that results in a
        # nonsensical response. Detect this early and return a clear error.
        from ...services.llm.llm import _circuit_breakers

        text_model_config = self._capability_models.get("text", {})
        _text_model_name = text_model_config.get("model", "")
        if "/" in _text_model_name:
            _cb_provider, _cb_model = _text_model_name.split("/", 1)
        else:
            _cb_provider, _cb_model = "openai", _text_model_name
        _cb_key = f"{_cb_provider}:{_cb_model}"
        _cb = _circuit_breakers.get(_cb_key)
        if _cb and _cb.state == "open":
            import time as _time_mod

            if _cb.last_failure_time and (_time_mod.time() - _cb.last_failure_time < _cb.timeout):
                observability.observe(
                    event_type=observability.ErrorEvents.INTERNAL_ERROR,
                    level=observability.EventLevel.ERROR,
                    data={
                        "circuit_breaker_key": _cb_key,
                        "failure_count": _cb.failure_count,
                        "state": _cb.state,
                        "request_id": request_id,
                    },
                    description=(
                        f"LLM circuit breaker is open for {_cb_key}. "
                        "Returning early with user-facing error."
                    ),
                )
                error_msg = (
                    "I'm temporarily unable to process requests due to a service "
                    "connectivity issue. Please verify the API key configuration "
                    "and try again in a moment."
                )
                streaming.stream(
                    "completed",
                    error_msg,
                    status="error",
                    processing_time_ms=int((time.time() - start_time) * 1000),
                )
                return MuxiResponse(role="assistant", content=error_msg)

        # Check if streaming is enabled for this request
        is_streaming = streaming_manager.is_streaming_enabled(request_id) if request_id else False

        # Clean message for streaming display — already extracted at the source
        # via the ``EnhancedMessage(original, enhanced)`` contract; no
        # re-parsing the wrapper here.
        display_msg = actual_message if is_streaming else message

        # Emit streaming event for processing start
        import random

        _thinking_messages = [
            "Thinking...",
            "Let me think about that...",
            "Working on it...",
            "Analyzing your request...",
            "Processing...",
            "Give me a moment...",
            "Let me work through this...",
            "On it...",
        ]
        streaming.stream(
            "thinking",
            random.choice(_thinking_messages),
            stage="process_sync_start",
            original_message=sanitize_message_preview(
                display_msg, 500
            ),  # Redact PII before streaming
            agent_name=agent_name,
            skip_clarification=skip_clarification,
            skip_rephrase=True,
        )

        # ===================================================================
        # EARLY WORKFLOW APPROVAL CHECK - SET BYPASS FLAG
        # ===================================================================
        # Check if this is a response to a workflow approval request
        # If so, we'll skip credential and clarification checks
        is_workflow_approval_response = False
        skip_security_check = False  # Flag to bypass security for credential/workflow responses
        if session_id and not skip_clarification:
            pending_clarification = await self._get_pending_clarification(session_id)
            if pending_clarification:
                clarification_type = pending_clarification.get("type")
                if clarification_type == "workflow_approval":
                    is_workflow_approval_response = True
                    # Set skip_clarification flag to bypass clarification analysis
                    skip_clarification = True
                    skip_security_check = True
                elif clarification_type in ["credential", "ambiguous_credential"]:
                    # Skip security check for credential input responses only
                    # Note: "redirect" mode does NOT bypass security - it redirects users to
                    # external credential management, so their response should NOT contain
                    # credentials and should undergo normal security analysis
                    skip_security_check = True

        # Check for ANY pending clarification (skip when recursing after clarification resolved)
        if session_id and not skip_clarification:
            # Check if we have a pending clarification for this session
            clarification_info = await self._get_pending_clarification(session_id)

            if clarification_info:

                if clarification_info.get("type") == "credential":
                    service = clarification_info.get("service")
                    # Store the credential
                    if self.credential_resolver:
                        try:
                            # Store the credential using the correct method
                            # Store as-is: string credentials remain strings, JSON remains JSON
                            # First try to extract token from text
                            # Extract token using UnifiedClarificationSystem
                            extracted_token = (
                                await self.clarification.extract_token_from_text(message)
                                if self.clarification
                                else None
                            )
                            if extracted_token:
                                cleaned_message = extracted_token
                            else:
                                cleaned_message = message.strip().strip('"').strip("'")

                            # Check if it looks like JSON
                            try:
                                import json

                                # Try to parse as JSON
                                parsed = json.loads(cleaned_message)
                                # If it's already a dict/list, use it as-is
                                if isinstance(parsed, (dict, list)):
                                    credential_value = parsed
                                else:
                                    # If it parsed to a primitive (string, number, bool), use the original string
                                    credential_value = cleaned_message
                            except (json.JSONDecodeError, ValueError):
                                # Not JSON, store as plain string
                                credential_value = cleaned_message

                            await self.credential_resolver.store_credential(
                                user_id=user_id,
                                service=service,
                                credentials=credential_value,
                                mcp_service=self.mcp_service,
                            )

                            # Asynchronously update credential name with smart discovery
                            # This happens after storage so credentials are available for MCP
                            async def update_credential_name():
                                try:
                                    print(
                                        f"\n\n[DEBUG] Starting async credential name update for {service}/{user_id}"
                                    )
                                    # Re-initialize MCP connection with new credentials
                                    # and discover the account name
                                    await self.credential_resolver.update_credential_name_with_discovery(
                                        user_id=user_id,
                                        service=service,
                                        mcp_service=self.mcp_service,
                                    )
                                except Exception:
                                    # Silent failure - credential still works with generic name
                                    pass

                            # Fire and forget - don't wait for completion, but track errors
                            self._create_tracked_task(
                                update_credential_name(),
                                name=f"update_credential_name_{service}_{user_id}",
                            )

                            # Get the original message that triggered the clarification
                            original_message = clarification_info.get("original_message")

                            # Clean up pending clarification (must be synchronous to prevent
                            # stale state on subsequent requests in the same session)
                            await self._delete_pending_clarification_sync(session_id)

                            # Track service use in session history
                            if session_id and service:
                                if session_id not in self._session_service_history:
                                    self._session_service_history[session_id] = set()
                                self._session_service_history[session_id].add(service)

                            # If we have the original message, retry it now with credentials stored
                            if original_message:
                                # Recursively call _process_sync_chat with the original message.
                                # IMPORTANT: Skip clarification to avoid infinite loop.
                                # ``message`` and ``original_message`` are both the bare
                                # user text here — the wrapper hasn't been re-applied for
                                # this re-entry, and downstream observability emits read
                                # ``actual_message`` which now equals the user's request.
                                return await self._process_sync_chat(
                                    message=original_message,
                                    user_id=user_id,
                                    session_id=session_id,
                                    request_id=request_id,
                                    agent_name=agent_name,
                                    skip_clarification=True,
                                    original_message=original_message,
                                )
                            else:
                                # Fallback if no original message stored
                                return MuxiResponse(
                                    role="assistant",
                                    content=(
                                        f"Thank you! I've saved your {service.capitalize()} credentials. "
                                        "You can now retry your request."
                                    ),
                                )
                        except Exception as e:

                            observability.observe(
                                event_type=observability.ErrorEvents.INTERNAL_ERROR,
                                level=observability.EventLevel.ERROR,
                                data={"error": str(e), "service": service},
                                description=f"Failed to store credential: {str(e)}",
                            )
                            return MuxiResponse(
                                role="assistant",
                                content=(
                                    "I encountered an error saving your credentials. "
                                    "Please try again or contact support if the issue persists."
                                ),
                            )

                elif clarification_info.get("type") == "ambiguous_credential":
                    # Handle ambiguous credential selection response
                    service = clarification_info.get("service")
                    user_id = clarification_info.get("user_id")
                    available_credentials = clarification_info.get("available_credentials", [])
                    ordered_credentials = clarification_info.get("ordered_credentials", [])

                    # Parse the user's selection
                    selected_credential = None
                    try:
                        # ``actual_message`` is the bare user request, computed once
                        # at the top of ``_process_sync_chat`` from the
                        # ``original_message`` parameter (or fallback). No inline
                        # extraction here.
                        import re

                        # Deterministic pinning (Response Envelope UI): a
                        # ui_response hint that matched the clarification's
                        # options widget selects the credential without
                        # re-interpretation of the message text.
                        if pinned_ui_value:
                            for cred in available_credentials:
                                cred_name = cred["name"] if isinstance(cred, dict) else cred
                                if cred_name == pinned_ui_value:
                                    selected_credential = cred
                                    break

                        numbers = re.findall(r"\d+", actual_message.strip())
                        if selected_credential:
                            pass  # Pinned deterministically above
                        elif numbers:
                            # User selected by number
                            choice_index = int(numbers[0]) - 1  # Convert to 0-based index
                            if ordered_credentials and 0 <= choice_index < len(ordered_credentials):
                                # Use ordered credentials
                                selected_idx = (
                                    ordered_credentials[choice_index] - 1
                                )  # ordered_credentials is 1-based
                                if 0 <= selected_idx < len(available_credentials):
                                    selected_credential = available_credentials[selected_idx]
                            elif 0 <= choice_index < len(available_credentials):
                                # Fallback to original order
                                selected_credential = available_credentials[choice_index]
                        else:
                            # User selected by name
                            message_lower = actual_message.lower().strip()
                            for cred in available_credentials:
                                cred_name = cred["name"] if isinstance(cred, dict) else cred
                                if (
                                    cred_name.lower() in message_lower
                                    or message_lower in cred_name.lower()
                                ):
                                    selected_credential = cred
                                    break

                        if selected_credential and self.credential_resolver:
                            # Cache credential using shared helper
                            cred_name = (
                                selected_credential["name"]
                                if isinstance(selected_credential, dict)
                                else selected_credential
                            )
                            await self._cache_selected_credential(service, cred_name, user_id)

                            # Get the original message and clean up
                            # Try both "original_message" and "original_request" for compatibility
                            original_message = clarification_info.get(
                                "original_message"
                            ) or clarification_info.get("original_request")
                            await self._delete_pending_clarification_sync(session_id)

                            # Track service use in session history
                            if session_id and service:
                                if session_id not in self._session_service_history:
                                    self._session_service_history[session_id] = set()
                                self._session_service_history[session_id].add(service)

                            # Retry the original message with the selected credential
                            if original_message:
                                # Just retry with the original message - the credential is already cached
                                # The agent doesn't need to know about the clarification that happened
                                # IMPORTANT: Skip clarification to avoid infinite loop

                                return await self._process_sync_chat(
                                    message=original_message,
                                    user_id=user_id,
                                    session_id=session_id,
                                    request_id=request_id,
                                    agent_name=agent_name,
                                    skip_clarification=True,
                                    original_message=original_message,
                                )
                            else:
                                return MuxiResponse(
                                    role="assistant",
                                    content=(
                                        f"Thank you! I've selected the {selected_credential['name']} account. "
                                        "You can now retry your request."
                                    ),
                                )
                        else:
                            # Selection parsing failed
                            return MuxiResponse(
                                role="assistant",
                                content=(
                                    "I didn't understand your selection. "
                                    "Please respond with a number (e.g., '1') or the account name."
                                ),
                            )

                    except Exception as e:
                        observability.observe(
                            event_type=observability.ErrorEvents.INTERNAL_ERROR,
                            level=observability.EventLevel.ERROR,
                            data={"error": str(e), "service": service},
                            description=f"Failed to process credential selection: {str(e)}",
                        )
                        return MuxiResponse(
                            role="assistant",
                            content="I encountered an error processing your selection. Please try again.",
                        )

                elif clarification_info.get("type") in [
                    "direct",
                    "brainstorm",
                    "planning",
                    "reactive",
                    "proactive",
                    "execution",
                ]:
                    # Handle general clarification response using unified system
                    observability.observe(
                        event_type=observability.ConversationEvents.CLARIFICATION_RESPONSE_RECEIVED,
                        level=observability.EventLevel.INFO,
                        data={
                            "session_id": session_id,
                            "clarification_type": clarification_info.get("type"),
                            "request_id": clarification_info.get("request_id"),
                        },
                        description=f"Processing {clarification_info.get('type')} clarification response",
                    )

                    # Use unified system to handle response
                    response_result = None
                    if self.clarification and clarification_info.get("request_id"):
                        try:
                            # ``actual_message`` is already the bare user response
                            # — see the top-of-function destructure of
                            # ``original_message``. No re-parsing needed.
                            response_result = await self.clarification.handle_response(
                                request_id=clarification_info.get("request_id"),
                                response=actual_message,
                                pinned_value=pinned_ui_value,
                            )

                            # ALWAYS clear the pending clarification after handling response
                            self._delete_pending_clarification(session_id)

                            if response_result.action == "clarify":
                                # Need more clarification - the UnifiedClarificationSystem already
                                # has the context and knows we need to ask another question
                                # We just need to store a new pending and return the question
                                clarify_response = MuxiResponse(
                                    role="assistant",
                                    content=response_result.question,
                                    metadata={"clarification": True},
                                )

                                # Options widget for enumerable choices
                                # (Response Envelope UI)
                                clarify_ui = None
                                if getattr(response_result, "options", None):
                                    from ...datatypes.ui import build_options_widget

                                    clarify_ui = self._attach_ui(
                                        clarify_response,
                                        [
                                            build_options_widget(
                                                prompt=response_result.question,
                                                options=response_result.options,
                                            )
                                        ],
                                        producer="clarification",
                                    )

                                if session_id:
                                    # Use the ORIGINAL request_id so the clarification state
                                    # (with depth counter) is preserved across rounds
                                    original_request_id = clarification_info.get(
                                        "request_id", request_id
                                    )
                                    new_pending = {
                                        "request_id": original_request_id,
                                        "type": (
                                            response_result.mode
                                            if hasattr(response_result, "mode")
                                            else "direct"
                                        ),
                                    }
                                    if clarify_ui:
                                        new_pending["ui_id"] = clarify_ui[0]["id"]
                                        new_pending["ui_options"] = [
                                            o["value"] for o in clarify_ui[0]["options"]
                                        ]
                                    self._set_pending_clarification(session_id, new_pending)

                                return clarify_response

                            elif response_result.action == "execute":
                                # If this was a credential selection, cache the credential
                                # in the MCP service before re-processing to avoid re-triggering
                                # AmbiguousCredentialError on the retry.
                                ctx = getattr(response_result, "context", None) or {}
                                selected_account = ctx.get("selected_account")
                                mcp_service_name = ctx.get("mcp_service")
                                if selected_account and mcp_service_name:
                                    await self._cache_selected_credential(
                                        mcp_service_name,
                                        selected_account,
                                        ctx.get("user_id", user_id),
                                    )

                                # Process the enhanced/final request. ``response_result.request``
                                # is the bare user text (the unified clarification system has
                                # not re-applied the marker wrapper), so it doubles as the
                                # original for observability.
                                return await self._process_sync_chat(
                                    message=response_result.request,
                                    agent_name=agent_name,
                                    user_id=user_id,
                                    session_id=session_id,
                                    request_id=request_id,
                                    skip_clarification=True,
                                    original_message=response_result.request,
                                )

                        except Exception as e:
                            observability.observe(
                                event_type=observability.ErrorEvents.INTERNAL_ERROR,
                                level=observability.EventLevel.WARNING,
                                data={"error": str(e)},
                                description=f"Failed to process clarification response: {e}",
                            )

                        # Legacy clarification handling removed - all handled by UnifiedClarificationSystem
                        # The unified system handles all clarification logic internally and returns
                        # the enhanced request when action="execute"

                elif clarification_info.get("type") == "workflow_approval":
                    # Handle workflow approval response
                    observability.observe(
                        event_type=observability.ConversationEvents.WORKFLOW_APPROVAL_RECEIVED,
                        level=observability.EventLevel.INFO,
                        data={
                            "session_id": session_id,
                            "workflow_id": clarification_info.get("workflow_id"),
                            "user_response": actual_message[:200],
                            "request_id": request_id,
                        },
                        description="Received user response to workflow approval request",
                    )

                    workflow_id = clarification_info.get("workflow_id")
                    original_message = clarification_info.get("original_message")

                    # Retrieve workflow from pending approvals
                    workflow = self.workflow_manager.get_pending_approval(workflow_id)

                    if workflow:
                        try:
                            # Process approval response using approval manager
                            # Returns a tuple: (ApprovalStatus, Optional[str])
                            approval_status, instructions = (
                                await self.approval_manager.process_approval_response(
                                    workflow=workflow, user_response=message
                                )
                            )

                            # Handle different approval outcomes
                            if approval_status == ApprovalStatus.APPROVED:
                                # Get preserved async intent from clarification info
                                use_async = clarification_info.get("use_async")
                                webhook_url = clarification_info.get("webhook_url")

                                # Clean up pending states
                                self._delete_pending_clarification(session_id)
                                self.workflow_manager.remove_pending_approval(workflow_id)

                                # Log initial state before recalculation

                                # If use_async was not set, recalculate based on workflow complexity
                                if use_async is None and workflow and workflow.tasks:
                                    total_complexity = sum(
                                        task.estimated_complexity
                                        for task in workflow.tasks.values()
                                    )
                                    estimated_minutes = (
                                        total_complexity * 0.5
                                    )  # Half minute per complexity point
                                    threshold_minutes = (
                                        self.async_threshold_seconds / 60
                                    )  # Convert seconds to minutes
                                    use_async = estimated_minutes > threshold_minutes

                                # Log final decision

                                # Check if we should execute async
                                if use_async:
                                    # Execute asynchronously (webhook or polling)
                                    return await self._execute_workflow_async(
                                        workflow=workflow,
                                        message=original_message or message,
                                        user_id=user_id,
                                        session_id=session_id,
                                        request_id=request_id,
                                        webhook_url=webhook_url,
                                    )
                                else:
                                    # Execute synchronously (existing code)
                                    return await self._execute_workflow(
                                        workflow=workflow,
                                        message=original_message or message,
                                        user_id=user_id,
                                        session_id=session_id,
                                        request_id=request_id,
                                    )

                            elif approval_status == ApprovalStatus.REJECTED:
                                # Clean up pending states
                                self._delete_pending_clarification(session_id)
                                self.workflow_manager.remove_pending_approval(workflow_id)

                                # Return rejection acknowledgment
                                return MuxiResponse(
                                    role="assistant",
                                    content=(
                                        "I understand. I've cancelled the workflow. "
                                        "Please let me know if you'd like me to try a different approach "
                                        "or if you have a different request."
                                    ),
                                    metadata={
                                        "workflow_cancelled": True,
                                        "workflow_id": workflow_id,
                                    },
                                )

                            elif approval_status == ApprovalStatus.MODIFIED:
                                # For modification requests, we need to handle this differently
                                # since process_approval_response only returns status and instructions
                                # Keep clarification state active and ask for more details
                                return MuxiResponse(
                                    role="assistant",
                                    content=(
                                        "I understand you'd like me to modify the plan. "
                                        f"{instructions if instructions else ''}\n"
                                        "Could you please specify what changes you'd like me to make? "
                                        "For example:\n"
                                        "- Add or remove specific steps\n"
                                        "- Change the order of operations\n"
                                        "- Use different tools or approaches\n"
                                        "- Adjust any parameters or settings"
                                    ),
                                    metadata={
                                        "workflow_id": workflow_id,
                                        "awaiting_modification_details": True,
                                        "requires_user_response": True,
                                    },
                                )

                            elif approval_status == ApprovalStatus.AWAITING_APPROVAL:
                                # Unclear response - ask for clarification
                                return MuxiResponse(
                                    role="assistant",
                                    content=instructions
                                    or (
                                        "I didn't understand your response to the workflow plan. "
                                        "Please respond with:\n"
                                        "- 'yes' or 'proceed' to approve the plan\n"
                                        "- 'no' or 'reject' to cancel it\n"
                                        "- Specific modifications you'd like me to make"
                                    ),
                                    metadata={
                                        "workflow_id": workflow_id,
                                        "approval_required": True,
                                        "requires_user_response": True,
                                    },
                                )
                            else:
                                # Unexpected status
                                return MuxiResponse(
                                    role="assistant",
                                    content=(
                                        "I encountered an unexpected response from the approval system. "
                                        "Please try again."
                                    ),
                                    metadata={
                                        "error": "unexpected_approval_status",
                                        "status": str(approval_status),
                                    },
                                )

                        except Exception as e:
                            observability.observe(
                                event_type=observability.ErrorEvents.INTERNAL_ERROR,
                                level=observability.EventLevel.ERROR,
                                data={"error": str(e), "workflow_id": workflow_id},
                                description=f"Failed to process workflow approval: {str(e)}",
                            )
                            return MuxiResponse(
                                role="assistant",
                                content=(
                                    "I encountered an error processing your approval response. "
                                    "Please try again or let me know if you'd like to start over."
                                ),
                            )
                    else:
                        # Workflow not found - it may have expired or been cleaned up
                        self._delete_pending_clarification(session_id)
                        return MuxiResponse(
                            role="assistant",
                            content=(
                                "I couldn't find the workflow you're responding to. "
                                "It may have expired. Please restate your request if you'd like me to try again."
                            ),
                        )

                # Handle general clarifications (reactive/proactive) with multi-turn support
                elif clarification_info.get("type") in ["reactive", "proactive", "multi_turn"]:
                    # Multi-turn clarification is handled entirely by UnifiedClarificationSystem
                    # When action="execute", the enhanced request is already in clarification_result.request
                    pass

        # ===================================================================
        # INITIAL ANALYSIS
        # ===================================================================
        # Extract the actual user message from formatted context if needed
        # display_message = message
        # if "=== CURRENT REQUEST ===" in message and "User:" in message:
        #     # Extract the user's actual message from the formatted context
        #     lines = message.split("\n")
        #     for i, line in enumerate(lines):
        #         if line.strip() == "=== CURRENT REQUEST ===" and i + 1 < len(lines):
        #             next_line = lines[i + 1].strip()
        #             if next_line.startswith("User:"):
        #                 # Handle multi-line messages
        #                 content_lines = []
        #                 first_line_content = next_line[5:].strip()
        #                 if first_line_content:
        #                     content_lines.append(first_line_content)
        #
        #                 # Collect subsequent lines until we hit another section
        #                 for j in range(i + 2, len(lines)):
        #                     line_content = lines[j].strip()
        #                     if line_content.startswith("===") or (not line_content and len(content_lines) > 0):
        #                         break
        #                     if line_content:
        #                         content_lines.append(line_content)
        #
        #                 display_message = " ".join(content_lines)
        #                 break
        #
        # Event 3: COMMENTED OUT - duplicate thinking event
        # # Emit initial thinking event with the clean user message
        # streaming.stream(
        #     "thinking",
        #     f"Understanding the user's request: {display_message[:500]}...",
        #     original_message=display_message,
        #     agent_requested=agent_name,
        #     user_id=str(user_id) if user_id else None
        # )

        # NOTE: User message buffer storage is handled by chat_orchestrator.chat()
        # via _store_user_message_async(). Removed duplicate storage here to
        # prevent wasting buffer capacity (each message was stored twice).

        # ===================================================================
        # EARLY SOP TAG MATCH - provide SOP context to clarification
        # ===================================================================
        # SOP tag matching is cheap (string comparison, no LLM call).
        # If the message matches a SOP, we pass the match as context to
        # the clarification system so IT can decide whether to proceed
        # or ask for more info.
        _matched_sop = None
        if not skip_clarification and self._ensure_sop_system():
            # Match against the bare user request — ``actual_message`` was
            # destructured at the top of the function from
            # ``original_message``. The previous regex-based inline
            # extraction was lossy on multi-line messages.
            _matched_sop = await self._find_relevant_sop(actual_message)
            if _matched_sop:
                _sop_display = _matched_sop.get("name", _matched_sop["id"])
                streaming.stream(
                    "progress",
                    f"Found procedure: {_sop_display}",
                    stage="sop_matched",
                    sop_id=_matched_sop["id"],
                    sop_name=_sop_display,
                    skip_rephrase=True,
                )
                observability.observe(
                    event_type=observability.ConversationEvents.SOP_MATCHED,
                    level=observability.EventLevel.INFO,
                    data={
                        "sop_id": _matched_sop["id"],
                        "sop_name": _matched_sop.get("name", _matched_sop["id"]),
                        "stage": "pre_clarification",
                    },
                    description=(
                        f"SOP '{_matched_sop['id']}' matched early, passing to clarification"
                    ),
                )

        # ===================================================================
        # CLARIFICATION CHECK - MUST HAPPEN BEFORE ANY AGENT SELECTION
        # ===================================================================

        # Determine if clarification should be skipped for this message
        # Honor the skip_clarification parameter if explicitly set
        if not skip_clarification:
            skip_clarification = await self._should_skip_clarification(message)

        # Log clarification bypass decision
        if skip_clarification:
            observability.observe(
                event_type=observability.ConversationEvents.CLARIFICATION_SKIPPED,
                level=observability.EventLevel.DEBUG,
                data={
                    "reason": (
                        "workflow_task"
                        if message and message.startswith("## Task:")
                        else "analyzer_clear"
                    ),
                    "is_workflow_task": message and message.startswith("## Task:"),
                },
                description="Clarification skipped for this request",
            )

        # Check if clarification is needed using unified system with request_id
        if (
            not skip_clarification
            # and not is_clarification_response
            and not agent_name
            and self.clarification
            and request_id
        ):
            # Check if we have pending clarification to handle response
            clarification_info = (
                await self._get_pending_clarification(session_id) if session_id else None
            )

            # Use unified clarification system with request_id
            try:
                if clarification_info and clarification_info.get("type") in [
                    "reactive",
                    "proactive",
                    "multi_turn",
                    "credential",  # Handle missing credential responses (user provides token)
                    "redirect",  # Handle missing credential redirect responses (e.g., help requests)
                ]:
                    # This is a response to an existing clarification - call handle_response
                    clarification_result = await self.clarification.handle_response(
                        request_id=request_id,
                        response=message,
                    )
                else:
                    # Handle pending credential response (must be before detection)
                    if self.credential_handler and session_id in self.credential_handler._pending:
                        response = await self.credential_handler.handle_credential_response(
                            message=message,
                            session_id=session_id,
                            user_id=user_id,
                        )
                        # The handler keeps its ``_pending`` entry exactly while
                        # the collect loop is still open (help request, invalid
                        # credential -> retry) and drops it once the loop is done
                        # (stored, duplicate, cancelled, stale). That is the
                        # signal for whether this turn ends the interaction.
                        collect_still_open = session_id in self.credential_handler._pending
                        if not collect_still_open:
                            await self._delete_pending_clarification_sync(session_id)
                        if response:
                            # Check if this is a dict response with continuation signal
                            if (
                                isinstance(response, dict)
                                and response.get("action") == "credential_stored"
                            ):
                                # Send success message first
                                success_response = MuxiResponse(
                                    role="assistant", content=response.get("message")
                                )

                                # If there's an original message to replay, process it now
                                if response.get("continue_with"):
                                    # Recursively process the original request now that
                                    # credentials are stored. ``response["continue_with"]``
                                    # is the saved bare user text from the credential
                                    # handler.
                                    continuation_response = await self._process_sync_chat(
                                        message=response["continue_with"],
                                        user_id=user_id,
                                        agent_name=agent_name,
                                        session_id=session_id,
                                        request_id=request_id,
                                        original_message=response["continue_with"],
                                    )
                                    # Combine the success message with the continuation response
                                    combined_content = f"{success_response.content}\n\n{continuation_response.content}"
                                    return MuxiResponse(role="assistant", content=combined_content)
                                else:
                                    return success_response
                            else:
                                # Simple string response (e.g., cancellation or error)
                                # A still-open loop (help, retry) is another turn
                                # that ends awaiting the user, so it carries the
                                # pending-interaction metadata that keeps the
                                # request out of COMPLETED. A closed loop
                                # (cancellation) is terminal and carries none.
                                return MuxiResponse(
                                    role="assistant",
                                    content=response,
                                    metadata=(
                                        {
                                            "clarification_type": "credential",
                                            "credential_mode": "collect",
                                        }
                                        if collect_still_open
                                        else None
                                    ),
                                )

                    # Check for credential needs FIRST (issue #54)
                    # BUT skip if this is a workflow approval response
                    credential_detection = None
                    if not is_workflow_approval_response:
                        credential_detection = await self.credential_handler.detect_credential_need(
                            message, user_id
                        )

                    if credential_detection:
                        # Handle based on detection type
                        if credential_detection["type"] == "CREDENTIAL_REQUEST":
                            service = credential_detection.get("service", "service")
                            streaming.stream(
                                "planning",
                                f"I need user credentials to access {service}. Let me sort it out...",
                                stage="credential_request",
                                service=service,
                                credential_type=credential_detection.get("type"),
                            )
                            # Direct credential request - handle immediately
                            result = await self.credential_handler.handle_credential_request(
                                message=message,
                                user_id=user_id,
                                detection_result=credential_detection,
                                session_id=session_id,
                            )

                            # Both credential modes leave the turn awaiting a
                            # user reply, so both store continuation state
                            # carrying this request_id: ``chat`` reuses it on
                            # the follow-up turn, which is what lets that turn
                            # close the entry ``_mark_turn_terminal`` deliberately
                            # left PROCESSING here. Without it the follow-up runs
                            # under a fresh id and the stale reaper rewrites the
                            # original to FAILED.
                            #
                            # ``redirect`` also drives help-request detection.
                            # ``collect`` uses a type of its own so the follow-up
                            # still falls through to the credential handler's own
                            # ``_pending`` loop below rather than being claimed by
                            # a clarification branch.
                            if session_id and result.get("action") in ("redirect", "collect"):
                                # MUST be synchronous: the user is expected to
                                # reply almost immediately with their token, and a
                                # fire-and-forget write can lose that race -- the
                                # reply then reads no pending state and starts a
                                # new request_id, which is the bug this guards.
                                await self._set_pending_clarification_sync(
                                    session_id,
                                    {
                                        "request_id": request_id,
                                        "type": (
                                            "redirect"
                                            if result.get("action") == "redirect"
                                            else CREDENTIAL_COLLECT_PENDING_TYPE
                                        ),
                                        "service": service,
                                    },
                                )

                            # Self-describing metadata, matching the vocabulary
                            # the other credential producers use. This response
                            # asks the user for credentials, so the turn is not
                            # finished -- ``_mark_turn_terminal`` reads these
                            # keys to keep the request out of COMPLETED.
                            credential_request_response = MuxiResponse(
                                role="assistant",
                                content=result["message"],
                                metadata={
                                    "clarification_type": "credential",
                                    "credential_mode": result.get("action"),
                                    "service": service,
                                },
                            )
                            if result.get("action") == "redirect":
                                # Declared credential portal (Response Envelope
                                # UI: action_link, formation-config provenance)
                                self._attach_ui(
                                    credential_request_response,
                                    [self._declared_portal_link(service)],
                                    producer="credential_redirect",
                                )
                            return credential_request_response
                        # SERVICE_USE now always returns None from detection
                        # so it won't reach here

                    # Build enhanced message with buffer memory context for clarification
                    enhanced_message = message
                    # Extract clean message if already enhanced
                    clean_current_message = message
                    if "=== CURRENT REQUEST ===" in message:
                        lines = message.split("\n")
                        for i, line in enumerate(lines):
                            if line.strip() == "=== CURRENT REQUEST ===" and i + 1 < len(lines):
                                next_line = lines[i + 1].strip()
                                if next_line.startswith("User:"):
                                    clean_current_message = next_line[5:].strip()
                                    break
                    if self.buffer_memory_manager and session_id:
                        try:
                            buffer_entries = await self.buffer_memory_manager.search_buffer_memory(
                                query="",
                                k=10,
                                filter_metadata={"user_id": user_id, "session_id": session_id},
                            )
                            if buffer_entries:
                                context_lines = []
                                for entry in reversed(buffer_entries):
                                    role = entry.get("metadata", {}).get("role", "user")
                                    content = entry.get("text", "")
                                    if content:
                                        if role == "user":
                                            context_lines.append(f"User: {content}")
                                        elif role == "assistant":
                                            context_lines.append(f"Assistant: {content}")
                                if context_lines:
                                    # Only add buffer context: keep the file results and
                                    # long-term memories of the original message.
                                    preserved_sections = _sections_to_preserve(message)

                                    enhanced_message = (
                                        f"=== CONVERSATION CONTEXT ===\n"
                                        f"{chr(10).join(context_lines)}\n\n"
                                        f"{preserved_sections}"
                                        f"=== CURRENT REQUEST ===\n"
                                        f"User: {clean_current_message}"
                                    )
                        except Exception:
                            pass  # Fall back to raw message if buffer search fails

                    clarification_context = {"user_id": user_id}

                    # If an SOP matched early, pass it as context so the
                    # clarification LLM can factor in the procedure match
                    if _matched_sop:
                        clarification_context["matched_sop"] = {
                            "id": _matched_sop["id"],
                            "name": _matched_sop.get("name", _matched_sop["id"]),
                            "description": _matched_sop.get("description", ""),
                            "tags": _matched_sop.get("tags", []),
                        }

                    # Check for cancellation before clarification analysis
                    if request_id and self.request_tracker.is_cancelled(request_id):
                        await self.request_tracker.clear_cancelled(request_id)
                        raise RequestCancelledException(request_id)

                    # This is a new request - check if clarification is needed
                    clarification_result = await self.clarification.needs_clarification(
                        message=enhanced_message,
                        request_id=request_id,
                        session_id=session_id,
                        context=clarification_context,
                        pinned_value=pinned_ui_value,
                    )

                if clarification_result.action == "clarify":
                    # Record clarification feature usage in telemetry
                    from ...services.telemetry import get_telemetry

                    telemetry = get_telemetry()
                    if telemetry:
                        telemetry.record_feature("clarification")

                    streaming.stream(
                        "thinking",
                        "I need to clarify something with the user...",
                        stage="clarification_needed",
                        clarification_question=(
                            clarification_result.question if clarification_result else None
                        ),
                        skip_rephrase=True,
                    )

                    clarify_response = MuxiResponse(
                        role="assistant",
                        content=clarification_result.question,
                        metadata={"clarification": True, "mode": clarification_result.mode},
                    )

                    # Response Envelope UI producers: an options widget when
                    # the interpretations are enumerable, and a declared
                    # portal action_link when this is a credential redirect.
                    ui_widgets = []
                    if clarification_result.options:
                        from ...datatypes.ui import build_options_widget

                        ui_widgets.append(
                            build_options_widget(
                                prompt=clarification_result.question,
                                options=clarification_result.options,
                            )
                        )
                    if clarification_result.mode == "redirect":
                        ui_widgets.append(
                            self._declared_portal_link(
                                (clarification_result.context or {}).get("mcp_service")
                            )
                        )
                    attached_ui = self._attach_ui(
                        clarify_response, ui_widgets, producer="clarification"
                    )

                    # Store minimal info - just request_id for reuse (plus the
                    # options widget id/values so a ui_response reply can be
                    # pinned deterministically against conversation state)
                    if session_id:
                        pending_data = {
                            "request_id": request_id,  # Essential for request_id reuse
                            "type": clarification_result.mode,  # Optional, for observability
                        }
                        for widget in attached_ui or []:
                            if widget.get("type") == "options":
                                pending_data["ui_id"] = widget["id"]
                                pending_data["ui_options"] = [o["value"] for o in widget["options"]]
                                break
                        self._set_pending_clarification(session_id, pending_data)

                    # Emit completed event so SDKs/CLIs know it's user's turn
                    completed_kwargs = {
                        "status": "awaiting_clarification",
                        "processing_time_ms": int((time.time() - start_time) * 1000),
                        "clarification": True,
                    }
                    if attached_ui:
                        completed_kwargs["ui"] = attached_ui
                    streaming.stream(
                        "completed",
                        clarification_result.question,
                        **completed_kwargs,
                    )

                    return clarify_response

                elif clarification_result.action == "message":
                    # Direct message response (e.g., credential redirect)
                    return MuxiResponse(
                        role="assistant",
                        content=clarification_result.question,
                        metadata={"message_type": clarification_result.mode},
                    )

                elif clarification_result.action == "execute":
                    # Clarification complete - clean up
                    pending = await self._get_pending_clarification(session_id)
                    if pending:
                        self._delete_pending_clarification(session_id)

                    # IMPORTANT: Don't replace the enhanced message!
                    # The 'message' variable already contains buffer memory context
                    # message = clarification_result.request  # <-- This would lose context!

                    # Continue with normal processing using enhanced message
            except Exception as e:
                observability.observe(
                    event_type=observability.ErrorEvents.INTERNAL_ERROR,
                    level=observability.EventLevel.WARNING,
                    data={"error": str(e)},
                    description=f"Unified clarification failed: {e}",
                )
                observability.observe(
                    event_type=observability.ErrorEvents.INTERNAL_ERROR,
                    level=observability.EventLevel.WARNING,
                    data={"error": str(e), "traceback": self._safe_format_traceback()},
                    description=f"Clarification analysis failed: {e}",
                )

        # ===================================================================
        # NON-ACTIONABLE MESSAGE FAST PATH
        # ===================================================================
        # Resolve actionability with SOP awareness — see
        # ``_resolve_actionability`` for the full rationale. A matched
        # SOP is by definition actionable and must never be silently
        # swallowed by the local-classifier fast path.
        is_actionable = await self._resolve_actionability(message, _matched_sop)

        if not is_actionable:
            observability.observe(
                event_type=observability.ConversationEvents.REQUEST_NON_ACTIONABLE,
                level=observability.EventLevel.DEBUG,
                data={
                    "message_type": "greeting_or_acknowledgment",
                    "fast_path": True,
                    "processing_skipped": ["workflow_analysis", "agent_selection", "tool_planning"],
                    "request_id": request_id,
                },
                description="Non-actionable message detected, using fast conversational path",
            )

            # Skip all heavy processing - go straight to persona
            streaming.stream(
                "progress",
                "Preparing response...",
                stage="response_preparation",
                skip_rephrase=True,
            )
            # stream_deltas: the persona output IS the final text on this
            # path (returned and completed-emitted verbatim below)
            response = await self._apply_persona(None, message, stream_deltas=True)

            # NOTE: Assistant response buffer storage is handled by
            # chat_orchestrator._process_sync_chat() after this returns.

            # Emit streaming completed event for fast path
            streaming.stream(
                "completed",
                response,
                status="success",
                processing_time_ms=int((time.time() - start_time) * 1000),
                fast_path=True,
            )

            return MuxiResponse(
                role="assistant",
                content=response,
                metadata={
                    "handled_by": "overlord_direct",
                    "is_actionable": False,
                    "fast_path": True,
                    "processing_time_ms": (time.time() - start_time) * 1000,
                },
            )

        # ===================================================================
        # WORKFLOW ANALYSIS AND DECOMPOSITION
        # ===================================================================

        observability.observe(
            event_type=observability.ConversationEvents.CLARIFICATION_REQUEST_SENT,
            level=observability.EventLevel.INFO,
            data={
                "session_id": session_id,
                "agent_name": agent_name,
                "auto_decomposition": self.auto_decomposition,
                "has_pending_clarifications": (
                    bool(await self._get_pending_clarification(session_id)) if session_id else False
                ),
                "message_preview": actual_message[:200],
            },
            description="Checking workflow analysis conditions",
        )

        # Check if we should analyze for workflow complexity.
        # Trigger when:
        # 1. No specific agent was requested (agent_name is None), AND
        # 2. EITHER ``auto_decomposition`` is enabled (LLM-driven
        #    decomposition for any sufficiently complex request), OR a
        #    SOP has already matched this request earlier in
        #    ``process_request``. A matched SOP encodes the formation
        #    author's explicit intent — "here is the procedure for this
        #    case" — and that intent overrides ``auto_decomposition``,
        #    which is fundamentally a knob about *unmatched* requests.

        # Initialize analysis variable (used later for scheduler routing)
        analysis = None

        # Check for workflow analysis and decomposition (complexity-based routing)
        if agent_name is None and (self.auto_decomposition or _matched_sop is not None):
            # Analyze request complexity
            try:
                # ``actual_message`` is the bare user request, computed once at
                # the top of this function from ``original_message``.

                # Build context with available SOPs for the analyzer
                analysis_context = {"request_tracker": self.request_tracker}
                if self._ensure_sop_system() and self.sop_system.enabled:
                    # GBAC Phase 3: the analyzer LLM only sees SOPs the
                    # requesting user's groups permit (no-op without groups/).
                    from ...services.gbac import enforcement as gbac

                    analysis_context["available_sops"] = gbac.filter_ids(
                        "sops", list(self.sop_system.sops.keys())
                    )

                # Check for cancellation before request analysis
                if request_id and self.request_tracker.is_cancelled(request_id):
                    await self.request_tracker.clear_cancelled(request_id)
                    raise RequestCancelledException(request_id)

                # SOP-template fast path: when an SOP was already matched
                # earlier in this request and is in deterministic
                # ``template`` mode, the analyzer's complexity score and
                # topic tags are not consulted by the downstream workflow
                # — the SOP itself is the plan. Skip the ~6-8 s
                # ``analyze_request`` LLM call and stub a minimal
                # ``RequestAnalysis``. The LLM analyzer's security check
                # is replaced by a fast heuristic regex screen; if the
                # heuristic flags anything suspicious we fall through to
                # the full LLM analyzer so the higher-confidence verdict
                # still runs and can block the request.
                if (
                    _matched_sop is not None
                    and _matched_sop.get("mode") == "template"
                    and not skip_security_check
                    and not self._looks_heuristically_suspicious(actual_message)
                ):
                    analysis = self._build_sop_template_analysis_stub()
                    observability.observe(
                        event_type=observability.ConversationEvents.WORKFLOW_ANALYSIS_SKIPPED,
                        level=observability.EventLevel.DEBUG,
                        data={
                            "reason": "sop_template_match",
                            "sop_id": _matched_sop["id"],
                            "sop_name": _matched_sop.get("name", _matched_sop["id"]),
                            "skipped_stage": "request_analyzer_llm",
                            "request_id": request_id,
                        },
                        description=(
                            f"Skipped LLM workflow analysis for SOP-template request "
                            f"'{_matched_sop['id']}' (heuristic security check passed)"
                        ),
                    )
                else:
                    analysis = await self.request_analyzer.analyze_request(
                        actual_message, context=analysis_context
                    )

                # SECURITY CHECK: Block security threats detected by LLM analyzer
                # Skip security check if this is a credential or workflow approval response
                if analysis.is_security_threat and not skip_security_check:
                    observability.observe(
                        event_type=observability.ConversationEvents.SECURITY_VIOLATION,
                        level=observability.EventLevel.WARNING,
                        data={
                            "reason": f"LLM detected {analysis.threat_type} attempt",
                            "threat_type": analysis.threat_type or "llm_detected",
                            "threat_level": "high",  # LLM detection is high confidence
                            "blocked": True,
                            "detection_confidence": 0.9,  # LLM analysis is highly confident
                            "detection_method": "request_analyzer",
                            "request_id": request_id,
                            "user_id": str(user_id) if user_id else None,
                            "session_id": session_id,
                        },
                        description=f"Security threat blocked by LLM analyzer: {analysis.threat_type}",
                    )

                    # Emit streaming event to inform user
                    streaming.stream(
                        "error",
                        "I can't process that request.",
                        stage="security_blocked",
                        request_id=request_id,
                    )

                    # Return error response
                    return MuxiResponse(
                        role="assistant",
                        content="I can't process that request.",
                    )

                # Emit topic extraction event if topics were generated
                if analysis.topics:
                    observability.observe(
                        event_type=observability.ConversationEvents.REQUEST_TOPICS_EXTRACTED,
                        level=observability.EventLevel.INFO,
                        data={
                            "topics": analysis.topics,
                            "topic_count": len(analysis.topics),
                            "complexity_score": analysis.complexity_score,
                            "analysis_method": (
                                "llm" if self.request_analyzer.llm else "heuristic"
                            ),
                        },
                        description=f"Extracted {len(analysis.topics)} topic tags from request",
                    )

                # FIRST: Check for scheduler intent - highest priority after security
                # This must run BEFORE SOP matching to prevent SOPs with generic
                # tags (e.g., "tasks") from intercepting scheduler requests.
                #
                # Skip when invoked by the scheduler firing an existing job: the
                # message is the stored execution_prompt being delivered, not a
                # new user request. Without this guard the intent classifier
                # treats phrases like "remind me to drink coffee" as a fresh
                # scheduling request and creates an orphan child job on every
                # firing instead of letting the agent deliver the reminder.
                if (
                    not is_scheduled_execution
                    and getattr(analysis, "is_scheduling_request", False)
                    and self.scheduler_service
                ):
                    return await self._handle_scheduling_request(
                        actual_message, user_id, start_time
                    )

                # Check for scheduler query (list/view scheduled jobs).
                # Same guard as above: a scheduled-execution invocation must
                # not be intercepted by the query handler either.
                if (
                    not is_scheduled_execution
                    and getattr(analysis, "is_scheduler_query_request", False)
                    and self.scheduler_service
                ):
                    try:
                        jobs = await self.scheduler_service.list_user_jobs(str(user_id))

                        if not jobs:
                            response_msg = "You don't have any scheduled jobs."
                        else:
                            job_lines = []
                            for j in jobs:
                                status = j.get("status", "active")
                                cron = j.get("cron_expression", "one-time")
                                title = j.get("title", "Untitled")
                                job_id = j.get("id", "?")
                                job_lines.append(
                                    f"- {title} (schedule: {cron}) [{status}] (ID: {job_id})"
                                )
                            response_msg = f"You have {len(jobs)} scheduled job(s):\n" + "\n".join(
                                job_lines
                            )

                        streaming.stream(
                            "completed",
                            response_msg,
                            status="success",
                            processing_time_ms=int((time.time() - start_time) * 1000),
                        )

                        return MuxiResponse(
                            role="assistant",
                            content=response_msg,
                            metadata={"handled_by": "scheduler_service", "job_count": len(jobs)},
                        )

                    except Exception as e:
                        observability.observe(
                            event_type=observability.ErrorEvents.SERVICE_UNAVAILABLE,
                            level=observability.EventLevel.ERROR,
                            data={
                                "service": "scheduler",
                                "error": str(e),
                                "user_id": str(user_id),
                            },
                            description=f"Scheduler service failed to list jobs: {str(e)}",
                        )
                        # Fall through to SOP / agent handling

                # Check for explicit SOP request
                if analysis.explicit_sop_request:
                    # User explicitly requested a specific SOP.
                    # GBAC Phase 3: a denied SOP takes the same "not found"
                    # path as a nonexistent one (no information leak), and
                    # the "available SOPs" list shown to the user is
                    # filtered to what their groups permit.
                    from ...services.gbac import enforcement as gbac

                    sop_id = analysis.explicit_sop_request
                    if (
                        self._ensure_sop_system()
                        and sop_id in self.sop_system.sops
                        and gbac.is_allowed("sops", sop_id)
                    ):
                        observability.observe(
                            event_type=observability.ConversationEvents.SOP_MATCHED,
                            level=observability.EventLevel.INFO,
                            data={
                                "sop_id": sop_id,
                                "sop_name": self.sop_system.sops[sop_id].get("name", sop_id),
                                "explicit_request": True,
                                "matched_score": 1.0,
                                "request_id": request_id,
                            },
                            description=f"Matched explicit SOP request: {sop_id}",
                        )

                        # Direct SOP invocation - bypass complexity analysis
                        return await self._process_with_workflow(
                            message=message,
                            analysis=analysis,
                            user_id=user_id,
                            session_id=session_id,
                            request_id=request_id,
                            relevant_sop=self.sop_system.sops[sop_id],
                            use_async=use_async,
                            webhook_url=webhook_url,
                            bypass_workflow_approval=bypass_workflow_approval,
                            original_message=actual_message,
                        )
                    else:
                        # SOP explicitly requested but not found - return error to user
                        if (
                            self.sop_system
                            and sop_id in self.sop_system.sops
                            and not gbac.is_allowed("sops", sop_id)
                        ):
                            # Exists but denied: log the permission decision
                            # (the user-facing path stays "not found").
                            gbac.observe_denied(
                                "sops",
                                sop_id,
                                user_id=str(user_id) if user_id else None,
                                request_id=request_id,
                            )
                        available_sops = gbac.filter_ids(
                            "sops",
                            list(self.sop_system.sops.keys()) if self.sop_system else [],
                        )
                        observability.observe(
                            event_type=observability.ConversationEvents.SOP_NOT_FOUND,
                            level=observability.EventLevel.WARNING,
                            data={
                                "requested_sop_id": sop_id,
                                "available_sops": available_sops,
                                "sop_system_enabled": self._ensure_sop_system(),
                                "request_id": request_id,
                            },
                            description=f"Requested SOP '{sop_id}' not found or disabled",
                        )

                        # Return clear error message to user
                        if available_sops:
                            available_list = ", ".join(f"'{s}'" for s in available_sops)
                            error_msg = (
                                f"I couldn't find the SOP '{sop_id}' that you requested. "
                                f"Available SOPs in this formation are: {available_list}. "
                                f"Please check the SOP name or update your formation configuration."
                            )
                        else:
                            error_msg = (
                                f"I couldn't find the SOP '{sop_id}' that you requested. "
                                f"This formation has no SOPs configured. "
                                f"Please add SOPs to your formation or check your request."
                            )

                        return MuxiResponse(
                            role="assistant",
                            content=error_msg,
                        )

                # SOP procedure execution: when a SOP matched earlier in
                # this request, run its procedure now. The user declared
                # exactly how this case should be handled, so we bypass
                # the analyzer's complexity verdict entirely — the SOP
                # IS the plan. Without this short-circuit the
                # SOP-template fast-path stub (complexity_score == 4.0)
                # falls below the default complexity_threshold (7.0),
                # the existing SOP-bypass at L7665 is skipped, and we
                # silently demote a declared procedure to single-agent
                # routing. That demotion was the second half of the
                # SOP regression: matching worked, execution didn't.
                if _matched_sop is not None:
                    return await self._process_with_workflow(
                        message=message,
                        analysis=analysis,
                        user_id=user_id,
                        session_id=session_id,
                        request_id=request_id,
                        use_async=use_async,
                        webhook_url=webhook_url,
                        relevant_sop=_matched_sop,
                        bypass_workflow_approval=bypass_workflow_approval,
                        original_message=actual_message,
                    )

                # Check if complexity exceeds threshold
                # Use workflow config threshold if available, otherwise fall back to overlord threshold
                threshold = (
                    self.workflow_config.complexity_threshold
                    if hasattr(self, "workflow_config")
                    else self.complexity_threshold
                )

                if analysis.complexity_score >= threshold:
                    # Protection: Skip workflow for non-actionable or simple informational messages
                    # even if they exceed the threshold
                    message_lower = actual_message.lower()

                    # FIRST: Check for relevant SOPs - SOPs override all protection logic
                    relevant_sop = await self._find_relevant_sop(actual_message)

                    if relevant_sop:
                        # SOP found - bypass all protection and force workflow
                        return await self._process_with_workflow(
                            message=message,
                            analysis=analysis,
                            user_id=user_id,
                            session_id=session_id,
                            request_id=request_id,
                            use_async=use_async,
                            webhook_url=webhook_url,
                            relevant_sop=relevant_sop,
                            bypass_workflow_approval=bypass_workflow_approval,
                            original_message=actual_message,
                        )

                    # No SOP found - apply normal protection logic
                    # Check if this is a simple greeting or non-actionable message
                    is_non_actionable = await self._is_non_actionable_for_workflow(message_lower)

                    if is_non_actionable:
                        # Fall through to normal agent selection
                        pass
                    else:
                        # Protection: Prevent workflow for simple questions
                        is_simple_question = await self._is_simple_question(message_lower)

                        if threshold <= 2.0 or is_simple_question:
                            # Fall through to normal agent selection
                            pass
                        else:
                            # Process with workflow orchestration
                            return await self._process_with_workflow(
                                message=message,
                                analysis=analysis,
                                user_id=user_id,
                                session_id=session_id,
                                request_id=request_id,
                                use_async=use_async,
                                webhook_url=webhook_url,
                                relevant_sop=None,
                                bypass_workflow_approval=bypass_workflow_approval,
                                original_message=actual_message,
                            )
            except RequestCancelledException:
                # Re-raise cancellation exceptions - don't catch them here
                raise
            except Exception as e:
                # Log error but continue with normal flow
                observability.observe(
                    event_type=observability.ErrorEvents.INTERNAL_ERROR,
                    level=observability.EventLevel.WARNING,
                    data={
                        "error": str(e),
                        "error_type": type(e).__name__,
                        "phase": "workflow_analysis",
                        "traceback": self._safe_format_traceback()[-500:],
                    },
                    description=f"Failed to analyze request for workflow: {type(e).__name__}: {str(e)}",
                )
                # Fall through to normal agent selection

        # Use existing agent selection logic if no specific agent requested
        if agent_name is None:
            # Emit streaming event for agent selection planning
            streaming.stream(
                "planning",
                "Determining the best agent to handle this request...",
                stage="agent_selection",
                message_preview=actual_message[:500],
                agent_requested=agent_name,
            )

            # Emit agent selection started event
            observability.observe(
                event_type=observability.ConversationEvents.OVERLORD_AGENT_SELECTION_STARTED,
                level=observability.EventLevel.INFO,
                data={"message": actual_message[:200]},
                description="Starting agent selection process",
            )

            # Use the bare user request for routing — the enhanced wrapper
            # contains protocol instructions that can trigger security checks
            # as false positives. ``actual_message`` was destructured at the
            # top of the function from ``original_message``.
            routing_message = actual_message

            try:
                agent_name = await self.select_agent_for_message(
                    routing_message,
                    request_id=request_id,
                    session_id=session_id,
                    user_id=user_id,
                )
            except SecurityViolation as e:
                # Security threat detected - but skip if this is a credential/workflow response
                if skip_security_check:
                    # Allow credential/workflow responses to bypass security
                    agent_name = None  # Will use default routing
                else:
                    # Security threat detected - log event and return error response
                    observability.observe(
                        event_type=observability.ConversationEvents.SECURITY_VIOLATION,
                        level=observability.EventLevel.WARNING,
                        data={
                            "reason": str(e),
                            "threat_type": e.threat_type,
                            "threat_level": "high",  # Security exception is high severity
                            "blocked": True,
                            "detection_confidence": 0.95,  # Security exception has very high confidence
                            "detection_method": "agent_selection",
                            "request_id": request_id,
                            "user_id": str(user_id) if user_id else None,
                            "session_id": session_id,
                        },
                        description=f"Security threat blocked during agent selection: {e.threat_type}",
                    )

                    # Emit streaming event to inform user
                    streaming.stream(
                        "error",
                        "I can't process that request.",
                        stage="security_blocked",
                        request_id=request_id,
                    )

                    # Return error response
                    return MuxiResponse(
                        role="assistant",
                        content="I can't process that request.",
                    )

            # Emit agent selection completed event
            observability.observe(
                event_type=observability.ConversationEvents.OVERLORD_AGENT_SELECTED,
                level=observability.EventLevel.INFO,
                data={"selected_agent": agent_name},
                description=f"Agent selection completed: {agent_name}",
            )

            # Record agent for session follow-up routing
            if session_id and agent_name:
                self.agent_router.record_session_agent(session_id, agent_name)

            # Emit streaming event for agent selection completion (user-friendly)
            if agent_name and agent_name != "None":
                streaming.stream(
                    "progress",
                    "I'll use an agent with the right capabilities to help the user with their request.",
                    stage="agent_selected",
                    selected_agent=agent_name,
                )

        # Check if overlord is accepting new requests
        if not await self.active_agent_tracker.can_accept_new_requests():
            raise OverlordShuttingDownError(
                "❌ Overlord is shutting down - not accepting new requests"
            )

        # Get the selected agent and process the message
        agent = self.get_agent(agent_name)

        # Mark agent as busy
        await self.active_agent_tracker.mark_agent_busy(agent_name)

        try:
            # Emit streaming event for agent processing
            streaming.stream(
                "progress", "Processing request...", stage="agent_processing", agent_name=agent_name
            )

            # Check for cancellation before agent processing
            if request_id and self.request_tracker.is_cancelled(request_id):
                await self.request_tracker.clear_cancelled(request_id)
                raise RequestCancelledException(request_id)

            # Resolve any request-level model override (e.g. trigger frontmatter).
            # Resolution failures degrade to the agent's own model - never fatal.
            override_model = None
            override_ref = self.get_request_model_override(request_id)
            if override_ref:
                override_model = await self.resolve_model_override(override_ref, source="request")

            # Process the message using the agent
            result = await agent.process_message(
                message,
                user_id=user_id,
                session_id=session_id,
                request_id=request_id,
                clean_chat_context=clean_chat_context,
                model_override=override_model,
            )

            # NOTE: Assistant response buffer storage is handled by
            # chat_orchestrator._process_sync_chat() after this returns.

            # Mark agent as idle
            await self.active_agent_tracker.mark_agent_idle(agent_name)

        except Exception as e:
            # On error, still mark agent as idle
            await self.active_agent_tracker.mark_agent_idle(agent_name)

            # Check if this is a credential error that needs clarification
            from ..credentials import AmbiguousCredentialError, MissingCredentialError

            # ``actual_message`` is the bare user request for credential-error
            # bookkeeping (we store it in clarification_info["original_message"]
            # so the recursive retry below has the un-wrapped text).
            actual_message_for_credential = actual_message

            if isinstance(e, MissingCredentialError):
                # Use unified system to handle credential request based on configuration
                if self.clarification and request_id:
                    try:
                        clarification_result = (
                            await self.clarification.handle_mcp_credential_request(
                                service_id=e.service, user_id=e.user_id, request_id=request_id
                            )
                        )

                        # Check if this is a redirect (no clarification needed)
                        if (
                            clarification_result.action == "message"
                            and clarification_result.mode == "redirect"
                        ):
                            # Apply persona to format the redirect message
                            formatted_content = await self._apply_persona(
                                clarification_result.question, message
                            )

                            redirect_response = MuxiResponse(
                                role="assistant",
                                content=formatted_content,
                                metadata={
                                    "credential_mode": "redirect",
                                    "service": e.service,
                                    "user_id": e.user_id,
                                    "session_id": session_id,
                                },
                            )
                            # Declared credential portal (Response Envelope UI:
                            # action_link with formation-config provenance)
                            self._attach_ui(
                                redirect_response,
                                [self._declared_portal_link(e.service)],
                                producer="credential_redirect",
                            )
                            return redirect_response

                        # For dynamic mode (future implementation), would store pending clarification
                        # and handle credential collection

                    except Exception as clarification_error:
                        observability.log_warning(
                            f"Failed to handle credential request via clarification: {clarification_error}"
                        )
                        # Fall through to default behavior

                # Fallback behavior if clarification system not available
                # Store pending clarification if we have a session
                if session_id:
                    self._set_pending_clarification(
                        session_id,
                        {
                            "type": "credential",
                            "service": e.service,
                            "user_id": e.user_id,
                            "timestamp": time.time(),
                            "original_message": actual_message_for_credential,  # Store the extracted message
                            "request_id": request_id,  # Essential for request_id reuse
                        },
                    )

                # Return a simple response asking for credentials
                service_display = e.service.capitalize()
                if e.service == "github":
                    service_display = "GitHub"

                # Use configured redirect message if available
                cred_config = (
                    self.formation_config.get("user_credentials", {})
                    if hasattr(self, "formation_config")
                    else {}
                )
                if cred_config.get("mode", "redirect") == "redirect":
                    redirect_message = cred_config.get(
                        "redirect_message",
                        "For security, credentials must be configured outside of this chat interface.\n"
                        "Please use your organization's credential management system to set up authentication.",
                    )
                    error_content = (
                        f"{redirect_message}\n\nService '{e.service}' requires authentication."
                    )
                else:
                    # Default message for dynamic mode or missing config
                    error_content = (
                        f"I need access to your {service_display} credentials to complete this task. "
                        f"Could you please provide your {service_display} personal access token?"
                    )

                # Apply persona to format the error message
                formatted_content = await self._apply_persona(error_content, message)

                # Create pending clarification state so we can detect help requests in next message
                if session_id and cred_config.get("mode", "redirect") == "redirect":
                    # Store clarification state in unified system
                    if self.clarification:
                        await self.clarification._create_state(
                            request_id=request_id,
                            original_request=message,
                            mode="redirect",
                            session_id=session_id,
                        )
                        # Add MCP service to state
                        state = await self.clarification._get_state(request_id)
                        if state:
                            state["mcp_service"] = e.service
                            state["user_id"] = e.user_id
                            await self.clarification._store_state(request_id, state)

                    # Also set pending clarification in overlord
                    self._set_pending_clarification(
                        session_id,
                        {
                            "request_id": request_id,
                            "type": "redirect",
                            "service": e.service,
                        },
                    )

                missing_credential_response = MuxiResponse(
                    role="assistant",
                    content=formatted_content,
                    metadata={
                        "clarification_requested": cred_config.get("mode", "redirect")
                        != "redirect",
                        "clarification_type": "missing_credential",
                        "credential_mode": cred_config.get("mode", "redirect"),
                        "service": e.service,
                        "user_id": e.user_id,
                        "session_id": session_id,
                    },
                )
                if cred_config.get("mode", "redirect") == "redirect":
                    # Declared credential portal (Response Envelope UI:
                    # action_link with formation-config provenance)
                    self._attach_ui(
                        missing_credential_response,
                        [self._declared_portal_link(e.service)],
                        producer="credential_redirect",
                    )
                return missing_credential_response

            elif isinstance(e, AmbiguousCredentialError):
                # Use unified system to handle credential error
                if self.clarification and request_id:
                    try:
                        clarification_result = await self.clarification.handle_credential_error(
                            error=e, request_id=request_id
                        )

                        # Update the clarification state with the original_request
                        state = await self.clarification._get_state(request_id)
                        if state:
                            state["original_request"] = actual_message_for_credential
                            await self.clarification._store_state(request_id, state)

                        # Options widget for the enumerable account choices
                        # (Response Envelope UI). Built before the pending is
                        # stored so the widget id rides along for the
                        # deterministic reply path.
                        credential_options_response = MuxiResponse(
                            role="assistant",
                            content="",  # Filled after persona formatting below
                            metadata={
                                "clarification_requested": True,
                                "clarification_type": "credential",
                                "service": e.service,
                                "user_id": e.user_id,
                                "session_id": session_id,
                            },
                        )
                        attached_ui = None
                        if clarification_result.options:
                            from ...datatypes.ui import build_options_widget

                            attached_ui = self._attach_ui(
                                credential_options_response,
                                [
                                    build_options_widget(
                                        prompt=clarification_result.question,
                                        options=clarification_result.options,
                                    )
                                ],
                                producer="clarification",
                            )

                        # Store pending clarification if we have a session
                        # Use "ambiguous_credential" (not "credential") so the response
                        # handler routes to the credential selection handler instead of
                        # treating the user's selection as a new credential to store.
                        # Must be synchronous to ensure the pending is stored before the
                        # response reaches the caller and the next message arrives.
                        if session_id:
                            pending_data = {
                                "type": "ambiguous_credential",
                                "service": e.service,
                                "user_id": e.user_id,
                                "timestamp": time.time(),
                                "original_message": actual_message_for_credential,
                                "available_credentials": e.available_credentials,
                                "ordered_credentials": getattr(e, "ordered_credentials", None),
                                "request_id": request_id,  # Essential for request_id reuse
                            }
                            if attached_ui:
                                pending_data["ui_id"] = attached_ui[0]["id"]
                                pending_data["ui_options"] = [
                                    o["value"] for o in attached_ui[0]["options"]
                                ]
                            await self._set_pending_clarification_sync(session_id, pending_data)

                        # Apply persona to the question
                        formatted_content = await self._apply_persona(
                            clarification_result.question, message
                        )

                        # Text carries the fallback duty: if persona
                        # rephrasing dropped any of the enumerated choices,
                        # re-append them so the text works without the widget.
                        if attached_ui:
                            option_values = [o["value"] for o in attached_ui[0]["options"]]
                            if not all(value in formatted_content for value in option_values):
                                option_lines = "\n".join(
                                    f"{i + 1}. {value}" for i, value in enumerate(option_values)
                                )
                                formatted_content = (
                                    f"{formatted_content}\n\nAvailable accounts:\n{option_lines}"
                                )

                        credential_options_response.content = formatted_content
                        return credential_options_response
                    except Exception as unified_error:
                        observability.observe(
                            event_type=observability.ErrorEvents.INTERNAL_ERROR,
                            level=observability.EventLevel.WARNING,
                            data={"error": str(unified_error)},
                            description=f"Failed to handle credential error with unified system: {unified_error}",
                        )
                        # Fall through to default error handling

                # Fallback if unified system not available
                # Generate clarification question manually
                service_display = e.service.capitalize()
                if e.service == "github":
                    service_display = "GitHub"

                # Format the credential options
                if hasattr(e, "ordered_credentials") and e.ordered_credentials:
                    # Use LLM ordering
                    ordered_names = []
                    for idx in e.ordered_credentials:
                        if 1 <= idx <= len(e.available_credentials):
                            ordered_names.append(e.available_credentials[idx - 1]["name"])
                else:
                    # Fallback to original order
                    ordered_names = [cred["name"] for cred in e.available_credentials]

                options_text = "\n".join([f"{i+1}. {name}" for i, name in enumerate(ordered_names)])

                # Create error message
                error_content = (
                    f"I found multiple {service_display} accounts for you. "
                    f"Which account would you like to use?\n\n"
                    f"Available accounts:\n{options_text}"
                )

            raise
        finally:
            # Clean up request-specific exclusions
            if request_id:
                await self.active_agent_tracker.cleanup_request(request_id)

        # Check if agent response contains clarification request
        agent_clarification = await self._check_agent_clarification_request(result, user_id)
        if agent_clarification:
            # Agent needs clarification - transform it into user clarification
            return await self._handle_agent_clarification_request(
                agent_clarification, result, message, agent_name, user_id
            )

        # Emit streaming event for response preparation
        streaming.stream(
            "progress",
            "Preparing response...",
            stage="response_preparation",
            has_persona=bool(getattr(self, "_default_persona", None)),
            response_format=getattr(self, "response_format", "markdown"),
            skip_rephrase=True,
        )

        # Apply persona to format the response (except for clarifications)
        if result and hasattr(result, "content"):
            if isinstance(result.content, str):
                # Simple string content - apply persona directly.
                # stream_deltas: this persona output becomes result.content
                # and is emitted verbatim in the terminal `completed` event
                # below (json/html post-wrapping is excluded by the gate in
                # _should_stream_response_deltas).
                formatted_content = await self._apply_persona(
                    result.content, message, session_id=session_id, stream_deltas=True
                )
                result.content = formatted_content
            elif isinstance(result.content, dict):
                # Dictionary content (e.g., from tool execution) - extract and format
                import json as json_lib

                extracted_text = None

                # Try to extract meaningful text from the dict structure
                if "content" in result.content:
                    content = result.content["content"]
                    if isinstance(content, dict) and "content" in content:
                        # Handle nested content.content structure
                        nested_content = content["content"]
                        if isinstance(nested_content, list):
                            # Extract text from content items
                            text_parts = []
                            for item in nested_content:
                                if isinstance(item, dict) and item.get("type") == "text":
                                    text_parts.append(item.get("text", ""))
                            if text_parts:
                                extracted_text = "\n".join(text_parts)
                        else:
                            extracted_text = str(nested_content)
                    elif isinstance(content, list):
                        # Direct list of content items
                        text_parts = []
                        for item in content:
                            if isinstance(item, dict) and item.get("type") == "text":
                                text_parts.append(item.get("text", ""))
                        if text_parts:
                            extracted_text = "\n".join(text_parts)
                    elif isinstance(content, str):
                        extracted_text = content

                # If we couldn't extract text, try other common patterns
                if not extracted_text:
                    if "result" in result.content:
                        extracted_text = str(result.content["result"])
                    elif "output" in result.content:
                        extracted_text = str(result.content["output"])
                    elif "text" in result.content:
                        extracted_text = str(result.content["text"])
                    else:
                        # Last resort - format as JSON
                        extracted_text = json_lib.dumps(result.content, indent=2)

                # Apply persona to the extracted text.
                # stream_deltas: same terminal path as the string branch
                # above -- persona output is the final `completed` content.
                formatted_content = await self._apply_persona(
                    extracted_text, message, session_id=session_id, stream_deltas=True
                )
                result.content = formatted_content

        # Apply response format wrapping (for JSON format) and HTML fixing
        if result and hasattr(result, "content") and hasattr(self, "response_format"):
            if self.response_format == "json" and result.content:
                # Wrap the content in JSON format
                import json as json_lib

                result.content = json_lib.dumps(
                    {"content": result.content, "type": "response", "format": "json"}, indent=2
                )
            elif self.response_format == "html" and result.content:
                # Fix and validate HTML content
                try:
                    from bs4 import BeautifulSoup

                    soup = BeautifulSoup(result.content, "html.parser")
                    result.content = soup.prettify()
                except ImportError:
                    # BeautifulSoup not available, leave content as-is
                    pass
                except Exception:
                    # HTML parsing failed, leave content as-is
                    pass

        # Event 10: COMMENTED OUT - not informative finalizing event (non-workflow path)
        # # Emit finalizing event
        # if result and hasattr(result, "content") and result.content:
        #     streaming.stream(
        #         "finalizing",
        #         "Preparing final response...",
        #         stage="response_content",
        #         content_length=len(result.content),
        #         has_artifacts=bool(getattr(result, 'artifacts', None)),
        #         has_metadata=bool(getattr(result, 'metadata', None))
        #     )

        # Emit final completion event with the actual content
        final_content = (
            result.content
            if (result and hasattr(result, "content"))
            else "Request completed successfully"
        )
        # Include artifacts in the completed event so streaming clients can download them
        completed_kwargs = {
            "status": "success",
            "processing_time_ms": int((time.time() - start_time) * 1000),
            "agent_used": agent_name,
        }
        # Include UI affordances so the SSE route can emit its `ui` event
        # at end-of-turn (Response Envelope UI)
        if result and getattr(result, "ui", None):
            completed_kwargs["ui"] = result.ui
        if result and hasattr(result, "artifacts") and result.artifacts:
            completed_kwargs["artifacts"] = [a.model_dump(mode="json") for a in result.artifacts]

            # Artifact Memory Phase 1: persist the produced artifacts in the
            # background after the response is delivered (PRD 1.1 -- capture
            # is async and non-blocking). Failures are isolated inside the
            # service and never affect the user response.
            if getattr(self, "artifact_memory", None):
                self._create_tracked_task(
                    self.artifact_memory.capture_response_artifacts(
                        list(result.artifacts),
                        user_id=user_id,
                        agent_id=agent_name,
                        conversation_id=session_id,
                    ),
                    name="artifact_memory_capture",
                )
        streaming.stream("completed", final_content, **completed_kwargs)

        # Note: We don't disable streaming here - let the client/test handle cleanup
        # This ensures all events can be consumed before the stream is closed
        # streaming.disable_streaming(request_id)

        return result

    async def would_need_workflow_approval(self, message: str, agent_name: Optional[str]) -> bool:
        """
        Quick check if request would need workflow approval.

        This is used by the async decision logic to avoid going async
        before user approval is obtained.
        """
        # No workflow if auto_decomposition disabled or specific agent requested
        if not self.auto_decomposition or agent_name is not None:
            return False

        try:
            # Use existing request analyzer
            analysis = await self.request_analyzer.analyze_request(message)

            # Would need approval if complex enough for workflow AND approval
            return (
                analysis.complexity_score >= self.complexity_threshold
                and analysis.complexity_score >= self.plan_approval_threshold
            )
        except Exception:
            # If analysis fails, assume no approval needed (safe default)
            return False

    async def _process_with_workflow(
        self,
        message: str,
        analysis: RequestAnalysis,
        user_id: str,
        session_id: Optional[str] = None,
        request_id: Optional[str] = None,
        relevant_sop: Optional[Dict] = None,
        use_async: Optional[bool] = None,
        webhook_url: Optional[str] = None,
        bypass_workflow_approval: bool = False,
        original_message: Optional[str] = None,
    ) -> MuxiResponse:
        """
        Process a complex request using workflow orchestration.

        This method handles requests that exceed the complexity threshold by:
        1. Determining if user approval is needed based on plan_approval_threshold
        2. Decomposing the request into a multi-agent workflow
        3. Either executing immediately or routing through approval flow

        When streaming is enabled via the streaming_manager, this method will
        emit events during workflow execution for real-time progress updates.

        Args:
            message: The user's request — typically already the bare text by
                the time we reach the workflow path (callers extract from the
                marker wrapper before invoking us), but treat ``message`` as
                potentially-wrapped legacy and ``original_message`` as the
                canonical bare value when supplied.
            analysis: RequestAnalysis object containing complexity score and decomposition hints
            user_id: User identifier
            session_id: Optional session identifier
            request_id: Optional request identifier
            relevant_sop: Optional SOP to use for workflow
            use_async: Optional async execution preference
            webhook_url: Optional webhook URL for async results
            original_message: Bare user text — used for observability emits
                so they don't dump the marker wrapper.

        Returns:
            MuxiResponse containing either workflow results or approval request
        """
        # Validate inputs
        self._validate_workflow_inputs(message, user_id, session_id, request_id)
        self._validate_workflow_analysis(analysis)

        # ``actual_message`` is the bare user request for observability.
        # Recursive callers pass ``original_message`` explicitly; legacy
        # callers fall back to ``message``.
        actual_message: str = original_message if original_message is not None else message

        try:
            # Emit streaming event for workflow planning
            streaming.stream(
                "planning",
                "This is a complex request. Let me break it down into steps...",
                stage="workflow_decomposition",
                complexity_score=analysis.complexity_score if analysis else None,
                message_preview=actual_message[:500],
            )

            # Emit workflow orchestration started event
            observability.observe(
                event_type=observability.ConversationEvents.OVERLORD_WORKFLOW_STARTED,
                level=observability.EventLevel.INFO,
                data={
                    "complexity_score": analysis.complexity_score,
                    "user_id": user_id,
                    "session_id": session_id,
                    "workflow_triggered": True,
                },
                description=f"Starting workflow orchestration (complexity: {analysis.complexity_score})",
            )

            # Record workflow feature usage in telemetry
            from ...services.telemetry import get_telemetry

            telemetry = get_telemetry()
            if telemetry:
                telemetry.record_feature("workflow")

            # Determine if approval is needed - ALWAYS if explicitly requested
            # UNLESS bypass_workflow_approval is True (e.g., from triggers)
            needs_approval = (
                analysis.is_explicit_approval_request  # User explicitly wants to see plan
                or analysis.complexity_score
                >= self.plan_approval_threshold  # Or complexity threshold met
            ) and not bypass_workflow_approval  # Skip approval if bypassed

            observability.observe(
                event_type=observability.ConversationEvents.CLARIFICATION_REQUEST_SENT,
                level=observability.EventLevel.INFO,
                data={
                    "complexity_score": analysis.complexity_score,
                    "plan_approval_threshold": self.plan_approval_threshold,
                    "needs_approval": needs_approval,
                    "bypass_workflow_approval": bypass_workflow_approval,
                    "message_preview": redact_message_preview(actual_message, 200),
                },
                description=f"Workflow approval decision: {'REQUIRED' if needs_approval else 'NOT REQUIRED'}"
                + (" (bypassed by flag)" if bypass_workflow_approval else ""),
            )

            # Use the passed relevant_sop if provided, otherwise search for SOPs
            workflow = None
            if relevant_sop:
                # SOP was already found and validated in _process_sync_chat
                mode = relevant_sop.get("mode", "template")
                bypass_approval = relevant_sop.get("bypass_approval", True)

                # Create enhanced message with SOP content
                sop_file = "sop_template_mode.md" if mode == "template" else "sop_guide_mode.md"
                from ..prompts.loader import PromptLoader

                try:
                    sop_content = PromptLoader.get(sop_file)
                    sop_instructions = f"<sop_execution_mode>\n{sop_content}\n</sop_execution_mode>"
                except KeyError:
                    sop_instructions = ""

                enhanced_message = (
                    f"<sop>\n{relevant_sop.get('content', '')}\n</sop>\n\n"
                    "<directives>\nThe following directives in the SOP should be interpreted:\n"
                    "- [agent:name] - Route to the specified agent\n"
                    "- [mcp:tool] - Use the specified MCP tool\n"
                    "- [file:path] - Include the specified file content\n"
                    "- [critical] - This step cannot be optimized away\n"
                    "</directives>\n\n"
                    f"{sop_instructions}\n\n"
                    f"<user_request>\n{message}\n</user_request>\n\n"
                )

                # Pass to decomposer with SOP context
                workflow = await self.task_decomposer.decompose_request(
                    request=enhanced_message,
                    context={
                        "available_agents": list(self.agents.keys()),
                        "sop_mode": mode,
                        "sop_id": relevant_sop["id"],
                        "sop_model": relevant_sop.get("model"),
                    },
                    analysis=analysis,
                    requires_approval=needs_approval if not bypass_approval else False,
                )

                # Propagate SOP synthesis preference to the workflow so
                # _synthesize_workflow_results can respect it later.
                if workflow and not relevant_sop.get("synthesis", True):
                    workflow.skip_synthesis = True

                # Log SOP execution
                observability.observe(
                    event_type=observability.ConversationEvents.SOP_EXECUTED,
                    level=observability.EventLevel.INFO,
                    data={
                        "sop_id": relevant_sop["id"],
                        "sop_name": relevant_sop["name"],
                        "workflow_id": workflow.id if workflow else None,
                        "mode": mode,
                        "bypass_approval": bypass_approval,
                        "synthesis": relevant_sop.get("synthesis", True),
                    },
                    description=f"Passed SOP '{relevant_sop['name']}' to decomposer in {mode} mode",
                )
            elif self._ensure_sop_system():
                # Fallback: search for SOPs if none was passed (shouldn't happen in normal flow)
                fallback_sop = await self._find_relevant_sop(actual_message)
                if fallback_sop:
                    # Recursive call with the found SOP
                    return await self._process_with_workflow(
                        message=message,
                        analysis=analysis,
                        user_id=user_id,
                        session_id=session_id,
                        request_id=request_id,
                        relevant_sop=fallback_sop,
                        bypass_workflow_approval=bypass_workflow_approval,
                        original_message=actual_message,
                    )

            # Fall back to standard decomposition if no SOP found
            if workflow is None:
                # Build enhanced message with buffer memory context
                enhanced_message = message
                if self.buffer_memory_manager and session_id:
                    # Get buffer memory for context using search with empty query
                    buffer_entries = await self.buffer_memory_manager.search_buffer_memory(
                        query="",  # Empty query to get all recent messages
                        k=20,  # Limit to 20 messages
                        filter_metadata={"user_id": user_id, "session_id": session_id},
                    )

                    if buffer_entries:
                        # Build conversation context
                        context_lines = []
                        for entry in buffer_entries:
                            role = entry.get("metadata", {}).get("role", "user")
                            content = entry.get("text", "")  # Changed from "message" to "text"
                            if role == "user":
                                context_lines.append(f"User: {content}")
                            elif role == "assistant":
                                context_lines.append(f"Assistant: {content}")

                        if context_lines:
                            enhanced_message = (
                                f"=== CONVERSATION CONTEXT ===\n"
                                f"{chr(10).join(context_lines)}\n\n"
                                f"=== CURRENT REQUEST ===\n"
                                f"{message}"
                            )

                # Decompose the request into a workflow

                workflow = await self.task_decomposer.decompose_request(
                    request=enhanced_message,
                    context={"available_agents": list(self.agents.keys())},
                    analysis=analysis,
                    requires_approval=needs_approval,
                )

            # NEW: Make async decision based on workflow time estimate
            if use_async is None and workflow and workflow.tasks:
                # SOPs with bypass_approval are pre-planned workflows where the user
                # is waiting synchronously for the result -- async mode would return a
                # job ID instead of the answer, which is never the right behaviour.
                if relevant_sop and relevant_sop.get("bypass_approval", True):
                    use_async = False

            if use_async is None and workflow and workflow.tasks:
                # Calculate estimated time based on task complexity
                total_complexity = sum(
                    task.estimated_complexity for task in workflow.tasks.values()
                )
                # More realistic time estimate: ~30 seconds per complexity point
                estimated_minutes = total_complexity * 0.5

                # Decide async based on configured threshold
                threshold_minutes = self.async_threshold_seconds / 60  # Convert seconds to minutes
                use_async = estimated_minutes > threshold_minutes

                observability.observe(
                    event_type=observability.ConversationEvents.ASYNC_THRESHOLD_DETECTED,
                    level=observability.EventLevel.INFO,
                    data={
                        "estimated_minutes": estimated_minutes,
                        "threshold_minutes": threshold_minutes,
                        "decision": "async" if use_async else "sync",
                        "reason": "workflow_time_estimate",
                        "total_complexity": total_complexity,
                        "task_count": len(workflow.tasks),
                    },
                    description=(
                        f"Workflow async decision: {estimated_minutes:.1f} min estimated, "
                        f"{'async' if use_async else 'sync'} mode selected"
                    ),
                )

            # Store workflow for tracking
            workflow_id = workflow.id

            self.workflow_manager.track_workflow(workflow, user_id)

            # Note: user_id is tracked separately in active_workflows
            # The Workflow model doesn't support user_id as an attribute

            # Check if workflow actually requires approval (not just needs_approval)
            # This accounts for bypass_approval from SOPs
            if workflow.requires_approval:
                # Route to approval handler
                return await self._handle_workflow_approval(
                    workflow=workflow,
                    message=message,
                    user_id=user_id,
                    session_id=session_id,
                    request_id=request_id,
                    use_async=use_async,
                    webhook_url=webhook_url,
                )
            else:
                # Execute immediately without approval

                # Check if we should execute async or sync
                if use_async:
                    # Execute asynchronously (webhook or polling)

                    result = await self._execute_workflow_async(
                        workflow=workflow,
                        message=message,
                        user_id=user_id,
                        session_id=session_id,
                        request_id=request_id,
                        webhook_url=webhook_url,
                    )
                else:
                    # Execute synchronously

                    # Never use stream=True for _execute_workflow when using streaming manager
                    # The streaming manager handles streaming via events, not generators
                    result = await self._execute_workflow(
                        workflow=workflow,
                        message=message,
                        user_id=user_id,
                        session_id=session_id,
                        request_id=request_id,
                        stream=False,  # Always False - streaming happens via events
                    )

                # Emit the final response content as a streaming event
                if result and hasattr(result, "content"):
                    streaming.stream(
                        "content",
                        result.content if isinstance(result.content, str) else str(result.content),
                        stage="final_response",
                        workflow_id=workflow_id,
                    )

                return result

        except Exception as e:
            # Clean up on error
            if "workflow_id" in locals():
                failed_workflow = self.workflow_manager.get_active_workflow(workflow_id)
                if failed_workflow:
                    # Mark as failed and move to history
                    if hasattr(failed_workflow, "status"):
                        failed_workflow.status = WorkflowStatus.FAILED
                    if hasattr(failed_workflow, "completed_at"):
                        failed_workflow.completed_at = datetime.now()
                    # Note: Workflow model doesn't have error_message field
                    # Error details are logged in observability events below

                    self.workflow_manager.complete_workflow(workflow_id, failed_workflow)

            observability.observe(
                event_type=observability.ErrorEvents.INTERNAL_ERROR,
                level=observability.EventLevel.ERROR,
                data={"error": str(e), "phase": "workflow_processing"},
                description=f"Failed to process workflow: {str(e)}",
            )

            # Fall back to simple response
            return MuxiResponse(
                role="assistant",
                content=(
                    "I encountered an error while planning a complex workflow for your request. "
                    "Let me try a simpler approach to help you."
                ),
                metadata={
                    "error": "workflow_processing_failed",
                    "fallback": True,
                },
            )

    async def _handle_workflow_approval(
        self,
        workflow: Workflow,
        message: str,
        user_id: str,
        session_id: Optional[str] = None,
        request_id: Optional[str] = None,
        use_async: Optional[bool] = None,
        webhook_url: Optional[str] = None,
    ) -> MuxiResponse:
        """
        Handle workflow approval flow.

        Stores the pending workflow and generates an approval message for the user.
        If session_id is provided, stores clarification info for handling the response.
        """

        # Validate inputs
        self._validate_workflow_inputs(message, user_id, session_id, request_id)
        self._validate_workflow_object(workflow)

        # Store pending workflow
        self.workflow_manager.add_pending_approval(workflow)

        # Generate approval message using approval manager

        approval_message = await self.approval_manager.present_plan_for_approval(workflow)

        # Store clarification info if session_id exists.
        # MUST be synchronous: the user receives the approval prompt and is
        # expected to reply almost immediately ("Yes, please proceed"). If
        # the pending-clarification write is fire-and-forget, the user's
        # reply can race past it, _get_pending_clarification returns None
        # on the next request, the workflow_approval branch is skipped,
        # and the approval message is treated as a fresh, contextless
        # prompt. Same fix is applied at the ambiguous_credential path
        # for the same reason.
        if session_id:
            await self._set_pending_clarification_sync(
                session_id,
                {
                    "type": "workflow_approval",
                    "workflow_id": workflow.id,
                    "original_message": message,
                    "user_id": user_id,
                    "request_id": request_id,
                    "use_async": use_async,  # Preserve async intent
                    "webhook_url": webhook_url,  # Preserve webhook URL
                },
            )

            # Note: Verification happens through buffer memory KV store
            observability.observe(
                event_type=observability.ConversationEvents.REQUEST_PROCESSING,
                level=observability.EventLevel.INFO,
                data={"session_id": session_id, "workflow_id": workflow.id},
                description="Workflow approval stored in buffer memory",
            )

        # Return response with approval message
        response = MuxiResponse(
            role="assistant",
            content=approval_message,
            metadata={
                "workflow_id": workflow.id,
                "approval_required": True,
                "requires_user_response": True,
            },
        )

        return response

    async def _should_execute_workflow_async(
        self, workflow: Workflow, original_message: str
    ) -> bool:
        """
        Determine if approved workflow should execute asynchronously.

        This re-applies the async decision logic after approval is obtained.
        """
        # Get async configuration
        async_webhook_url = self.formation_config.get("async", {}).get("webhook_url")
        threshold_seconds = getattr(self, "async_threshold_seconds", 30)

        # Need webhook URL for async execution
        if not async_webhook_url:
            return False

        # Need time estimator
        if not hasattr(self, "time_estimator") or not self.time_estimator:
            return False

        try:
            # Re-estimate execution time (workflow execution only, not planning)
            context = {
                "workflow_id": workflow.id,
                "task_count": len(workflow.tasks),
                "complexity_scores": [
                    task.get("estimated_complexity", 3) for task in workflow.tasks.values()
                ],
            }

            estimated_time = await self.time_estimator.estimate_processing_time(
                request=f"Execute workflow: {original_message}",
                context=context,
            )

            if estimated_time is None:
                return False

            should_async = estimated_time > threshold_seconds

            # Log the decision
            observability.observe(
                event_type=observability.ConversationEvents.ASYNC_THRESHOLD_DETECTED,
                level=observability.EventLevel.INFO,
                data={
                    "workflow_id": workflow.id,
                    "estimated_time": estimated_time,
                    "threshold_seconds": threshold_seconds,
                    "decision": "async" if should_async else "sync",
                    "phase": "post_approval_execution",
                },
                description=f"Post-approval async decision: {'async' if should_async else 'sync'}",
            )

            return should_async

        except Exception as e:
            # Default to sync if estimation fails
            observability.observe(
                event_type=observability.ConversationEvents.ASYNC_PROCESSING_FAILED,
                level=observability.EventLevel.WARNING,
                data={"error": str(e), "workflow_id": workflow.id},
                description="Post-approval time estimation failed, using sync execution",
            )
            return False

    # Method removed - decomposer handles SOP conversion now

    async def _execute_workflow_async(
        self,
        workflow: Workflow,
        message: str,
        user_id: str,
        session_id: Optional[str] = None,
        request_id: Optional[str] = None,
        webhook_url: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Execute approved workflow asynchronously with webhook notification.
        """
        # Use provided webhook URL or fallback to configuration
        if not webhook_url:
            webhook_url = self.formation_config.get("async", {}).get("webhook_url")

        # Log webhook URL for debugging

        # Mark request as async for observability
        if hasattr(self, "observability_manager"):
            self.observability_manager.mark_request_async(request_id)

        # Return immediate response
        response_data = {
            "request_id": request_id,
            "status": "processing",
            "message": (
                "Your workflow has been approved and is now running in the background. "
                "I'll notify you when it's complete."
            ),
            "workflow_id": workflow.id,
            "timestamp": datetime.utcnow().isoformat(),
        }

        # Execute workflow in background
        task = asyncio.create_task(
            self._execute_workflow_background(
                workflow=workflow,
                message=message,
                user_id=user_id,
                session_id=session_id,
                request_id=request_id,
                webhook_url=webhook_url,
            )
        )

        # Store task reference in request state for lifecycle management
        from ..background.request_tracker import RequestStatus

        request_state = await self.request_tracker.get_request(request_id)
        if request_state:
            request_state.task_ref = task
            request_state.status = RequestStatus.RUNNING

        return response_data

    async def _execute_workflow_background(
        self,
        workflow: Workflow,
        message: str,
        user_id: str,
        session_id: Optional[str],
        request_id: Optional[str],
        webhook_url: str,
    ):
        """Execute workflow in background and send webhook notification."""
        # Log that background execution started

        try:
            # Execute the workflow normally
            result = await self._execute_workflow(
                workflow=workflow,
                message=message,
                user_id=user_id,
                session_id=session_id,
                request_id=request_id,
            )

            # Store completed status in buffer memory before removing from tracker
            import time

            final_status = {
                "status": "completed",
                "error": None,
                "completed_at": time.time(),
                "request_id": request_id,
            }
            await self.buffer_memory.kv_set(
                request_id,
                final_status,
                ttl=172800,  # 48 hours in seconds
                namespace="request_status",
            )
            # Completed requests stay in RequestTracker for client polling;
            # background cleanup purges them after the configured TTL.

            # Convert result to JSON-serializable format
            serializable_result = None
            if result:
                if hasattr(result, "content"):
                    # Handle MuxiResponse objects
                    serializable_result = {
                        "content": str(result.content),
                        "request_id": getattr(result, "request_id", None),
                        "status": getattr(result, "status", None),
                        "timestamp": getattr(result, "timestamp", None),
                    }
                elif isinstance(result, dict):
                    serializable_result = result
                else:
                    serializable_result = {"content": str(result)}

            # Send success webhook (reuse existing webhook logic if available)
            await self._send_completion_webhook(
                webhook_url=webhook_url,
                request_id=request_id,
                status="completed",
                result=serializable_result,
                workflow_id=workflow.id,
            )

            # Log after sending webhook

        except Exception as e:
            # Store failed status in buffer memory before removing from tracker
            import time

            final_status = {
                "status": "failed",
                "error": str(e),
                "completed_at": time.time(),
                "request_id": request_id,
            }
            await self.buffer_memory.kv_set(
                request_id,
                final_status,
                ttl=172800,  # 48 hours in seconds
                namespace="request_status",
            )
            # Completed requests stay in RequestTracker; TTL cleanup handles purging.

            # Send error webhook
            await self._send_completion_webhook(
                webhook_url=webhook_url,
                request_id=request_id,
                status="failed",
                error=str(e),
                workflow_id=workflow.id,
            )

    async def _get_webhook_url_for_request(self, request_id: str) -> Optional[str]:
        """
        Get the webhook URL for a specific request from the tracker.

        Args:
            request_id: The unique request identifier

        Returns:
            The webhook URL if found, None otherwise
        """
        request_state = await self.request_tracker.get_request(request_id)
        if request_state:
            return request_state.webhook_url
        return None

    async def _send_completion_webhook(
        self,
        webhook_url: str,
        request_id: Optional[str],
        status: str,
        workflow_id: Optional[str] = None,
        result: Optional[Dict[str, Any]] = None,
        error: Optional[str] = None,
        processing_time: Optional[float] = None,
    ):
        """
        Send webhook notification for completed workflow using webhook_manager with retries.

        This method now uses the webhook_manager which provides:
        - Automatic retries based on formation config
        - Timeout handling based on formation config
        - Exponential backoff between retries
        - Better error handling and logging
        """
        # Use webhook_manager for delivery with retries
        success = await self.webhook_manager.deliver_completion(
            webhook_url=webhook_url,
            request_id=request_id or "",
            result=result,
            error=error,
            processing_time=processing_time,
            processing_mode="async",
            user_id=None,  # Can be enhanced to pass actual user_id if needed
            formation_id=self.formation_id,
            # Retries and timeout are already configured in webhook_manager from formation config
        )

        if success:
            observability.observe(
                event_type=observability.ConversationEvents.WEBHOOK_SENT,
                level=observability.EventLevel.INFO,
                data={
                    "webhook_url": webhook_url,
                    "request_id": request_id,
                    "status": status,
                    "workflow_id": workflow_id,
                },
                description="Webhook notification sent successfully with retries",
            )
        else:
            observability.observe(
                event_type=observability.ConversationEvents.WEBHOOK_FAILED,
                level=observability.EventLevel.WARNING,
                data={
                    "webhook_url": webhook_url,
                    "request_id": request_id,
                    "status": status,
                    "workflow_id": workflow_id,
                },
                description="Webhook notification failed after all retries",
            )

    async def get_request_status(self, request_id: str) -> Dict[str, Any]:
        """
        Get status of a request from the existing dictionary.

        Args:
            request_id: The unique request identifier

        Returns:
            Dictionary containing request status information
        """
        from ..background.request_tracker import RequestStatus

        request_state = await self.request_tracker.get_request(request_id)
        if not request_state:
            # Check buffer memory for completed requests
            completed_status = await self.buffer_memory.kv_get(
                request_id, namespace="request_status"
            )
            if completed_status:
                return completed_status
            return {"error": "Request not found"}

        # Update status based on task state if task reference exists.
        # Only infer for entries still in a non-terminal state: a recorded
        # terminal (e.g. an escalated retry chain that ended FAILED with a
        # give-up report, whose chain task then exited normally) must not
        # be rewritten by this liveness heuristic.
        _non_terminal = (
            RequestStatus.PENDING,
            RequestStatus.PROCESSING,
            RequestStatus.RUNNING,
        )
        if request_state.task_ref and request_state.status in _non_terminal:
            if request_state.task_ref.done():
                if request_state.task_ref.cancelled():
                    request_state.status = RequestStatus.CANCELLED
                elif request_state.task_ref.exception():
                    request_state.status = RequestStatus.FAILED
                else:
                    request_state.status = RequestStatus.COMPLETED

        return {
            "request_id": request_id,
            "status": (
                request_state.status.value
                if hasattr(request_state.status, "value")
                else str(request_state.status)
            ),
            "progress": request_state.progress,
        }

    async def cancel_request(self, request_id: str) -> Dict[str, Any]:
        """
        Cancel a request using its stored task reference.

        Args:
            request_id: The unique request identifier to cancel

        Returns:
            Dictionary indicating success or failure of cancellation
        """

        request_state = await self.request_tracker.get_request(request_id)

        if request_state and request_state.task_ref and not request_state.task_ref.done():
            request_state.task_ref.cancel()

            # Store cancelled status in buffer memory before removing from tracker
            import time

            final_status = {
                "status": "cancelled",
                "error": None,
                "completed_at": time.time(),
                "request_id": request_id,
            }
            await self.buffer_memory.kv_set(
                request_id,
                final_status,
                ttl=172800,  # 48 hours in seconds
                namespace="request_status",
            )
            # Cancelled requests stay in RequestTracker; TTL cleanup handles purging.

            # Send cancellation webhook if configured
            if request_state.webhook_url:
                await self._send_completion_webhook(
                    webhook_url=request_state.webhook_url,
                    request_id=request_id,
                    status="cancelled",
                    workflow_id=None,
                )

            return {"success": True, "message": "Request cancelled"}

        return {"success": False, "message": "Cannot cancel (not found or already completed)"}

    async def _execute_workflow(
        self,
        workflow: Workflow,
        message: str,
        user_id: str,
        session_id: Optional[str] = None,
        request_id: Optional[str] = None,
        stream: bool = False,
    ) -> Union[MuxiResponse, AsyncGenerator[str, None]]:
        """
        Execute a workflow immediately without approval.

        This method orchestrates the execution of complex multi-task workflows,
        tracking progress and synthesizing results into a coherent response.

        Args:
            workflow: Workflow to execute
            message: The user's original message
            user_id: User identifier
            session_id: Optional session identifier
            request_id: Optional request identifier
            stream: If True, stream progress updates; if False, return complete response

        Returns:
            If stream=False: MuxiResponse with complete results
            If stream=True: AsyncGenerator yielding progress updates
        """
        # Validate inputs
        self._validate_workflow_inputs(message, user_id, session_id, request_id)
        self._validate_workflow_object(workflow)

        # Check for cancellation before workflow execution
        if request_id and self.request_tracker.is_cancelled(request_id):
            await self.request_tracker.clear_cancelled(request_id)
            raise RequestCancelledException(request_id)

        if stream:
            # Return async generator for streaming
            return self._execute_workflow_streaming(
                workflow=workflow,
                message=message,
                user_id=user_id,
                session_id=session_id,
                request_id=request_id,
            )

        # Non-streaming execution continues below
        workflow_id = workflow.id

        # Track workflow in active workflows
        self.workflow_manager.track_workflow(workflow, user_id)

        # Check if streaming is enabled for this request
        is_streaming = streaming_manager.is_streaming_enabled(request_id) if request_id else False

        try:
            # Setup progress tracking callback
            def progress_callback(wf_id: str, wf: Any):
                """Internal callback to track workflow progress."""
                if wf_id == workflow_id:
                    # Update our tracked workflow
                    self.workflow_manager.update_workflow_status(workflow_id, wf)

                    # Emit streaming event if streaming is enabled
                    if is_streaming:
                        progress = self.workflow_executor.get_workflow_progress(workflow_id)
                        if progress:
                            # Calculate percentage
                            total_tasks = progress.get("total_tasks", 0)
                            completed_tasks = progress.get("completed_tasks", 0)
                            if total_tasks > 0:
                                percentage = int((completed_tasks / total_tasks) * 100)
                                streaming.stream(
                                    "progress",
                                    f"Processing workflow tasks... ({completed_tasks}/{total_tasks} - {percentage}%)",
                                    stage="workflow_execution",
                                    workflow_id=workflow_id,
                                    progress=progress,
                                )

                    # Log progress
                    observability.observe(
                        event_type=observability.ConversationEvents.OVERLORD_TASK_DECOMPOSED,
                        level=observability.EventLevel.INFO,
                        data={
                            "workflow_id": workflow_id,
                            "status": (
                                wf.status.value if hasattr(wf.status, "value") else str(wf.status)
                            ),
                            "progress": self.workflow_executor.get_workflow_progress(workflow_id),
                        },
                        description=f"Workflow {workflow_id} progress update",
                    )

            # Add progress callback
            self.workflow_executor.add_progress_callback(progress_callback)

            # Build execution context
            execution_context = {
                "user_id": user_id,
                "session_id": session_id,
                "request_id": request_id,
                "original_message": message,
                "file_results": _file_results(message),
            }

            # Check if this is a STRICTLY LINEAR SOP workflow (each task depends
            # on exactly the previous one, forming a chain).  Fan-in patterns
            # (e.g., 3 independent tasks feeding 1 synthesis task) should NOT be
            # forced sequential -- the executor already respects the DAG via
            # build_execution_phases().
            is_sop_workflow = False
            if workflow.tasks:
                task_list = list(workflow.tasks.values())
                tasks_with_deps = [t for t in task_list if t.dependencies]
                if tasks_with_deps and len(tasks_with_deps) >= len(task_list) - 1:
                    # Most tasks have deps -- but is it a strict linear chain?
                    # Linear chain: every task with deps depends on exactly one
                    # predecessor, and that predecessor also depends on its
                    # predecessor (no fan-in or fan-out).
                    is_linear_chain = all(len(t.dependencies) == 1 for t in tasks_with_deps)
                    is_sop_workflow = is_linear_chain

            if is_sop_workflow:
                # Temporarily disable parallel execution for SOP workflows
                # to ensure proper data flow between dependent tasks
                original_parallel_setting = (
                    self.workflow_executor.config.behavior.enable_parallel_execution
                )
                self.workflow_executor.config.behavior.enable_parallel_execution = False
                observability.observe(
                    event_type=observability.ConversationEvents.OVERLORD_ROUTING_STARTED,
                    level=observability.EventLevel.INFO,
                    data={
                        "workflow_id": workflow_id,
                        "task_count": len(workflow.tasks),
                        "user_id": user_id,
                        "execution_mode": "sequential",
                        "reason": "SOP workflow with task dependencies",
                    },
                    description=f"Starting SEQUENTIAL execution of SOP workflow {workflow_id}",
                )
            else:
                original_parallel_setting = None

            # Execute workflow with resilience support
            observability.observe(
                event_type=observability.ConversationEvents.OVERLORD_ROUTING_STARTED,
                level=observability.EventLevel.INFO,
                data={
                    "workflow_id": workflow_id,
                    "task_count": len(workflow.tasks),
                    "user_id": user_id,
                },
                description=f"Starting execution of workflow {workflow_id}",
            )

            # Emit streaming event if streaming is enabled
            if is_streaming:
                streaming.stream(
                    "progress",
                    f"Executing workflow with {len(workflow.tasks)} tasks...",
                    stage="workflow_start",
                    workflow_id=workflow_id,
                    task_count=len(workflow.tasks),
                )

            # Use the ResilientWorkflowExecutor directly (which has our capability fixes)
            # The resilient_workflow_manager has architectural issues with workflow execution
            completed_workflow = await self.workflow_executor.execute_workflow(
                workflow, context=execution_context
            )

            # Collect all task results
            task_results = []
            for task in completed_workflow.tasks.values():
                # Handle both enum objects and string values due to use_enum_values=True
                # Check for both COMPLETED and DONE statuses (both are success states)
                if task.status in SUCCESS_STATE_VALUES or task.status in SUCCESS_STATES:
                    task_result = {
                        "task_id": task.id,
                        "description": task.description,
                        "outputs": task.result or {},
                        "status": "completed",
                    }
                    task_results.append(task_result)
                elif task.status in {TaskStatus.FAILED, TaskStatus.FAILED.value, "failed"}:
                    task_result = {
                        "task_id": task.id,
                        "description": task.description,
                        "error": task.error_message or "Unknown error",
                        "status": "failed",
                    }
                    task_results.append(task_result)

            # Emit streaming event for synthesis if streaming is enabled
            if is_streaming:
                streaming.stream(
                    "thinking",
                    "Synthesizing results from all completed tasks...",
                    stage="workflow_synthesis",
                    workflow_id=workflow_id,
                    skip_rephrase=True,
                )

            # Synthesize final response from task results
            final_response = await self._synthesize_workflow_results(
                task_results, message, workflow
            )

            # Collect artifacts from all tasks
            all_artifacts = []
            for task_id, task in completed_workflow.tasks.items():
                # Check if task completed successfully and has result (both COMPLETED and DONE are success states)
                if task.status in SUCCESS_STATE_VALUES or task.status in SUCCESS_STATES:
                    if task.result and isinstance(task.result, dict):
                        # Check if artifacts are in the result
                        if "artifacts" in task.result:
                            artifacts_output = task.result["artifacts"]
                            if isinstance(artifacts_output, dict) and "result" in artifacts_output:
                                artifact_list = artifacts_output["result"]
                                if isinstance(artifact_list, list):
                                    all_artifacts.extend(artifact_list)

            # Add artifacts to final response if any were collected
            if all_artifacts:
                final_response.artifacts = all_artifacts

            # Add workflow metadata
            final_response.metadata = final_response.metadata or {}
            final_response.metadata.update(
                {
                    "workflow_id": workflow_id,
                    "workflow_status": (
                        completed_workflow.status.value
                        if hasattr(completed_workflow.status, "value")
                        else str(completed_workflow.status)
                    ),
                    "total_tasks": len(workflow.tasks),
                    "completed_tasks": len(
                        [t for t in task_results if t.get("status") == "completed"]
                    ),
                    "failed_tasks": len([t for t in task_results if t.get("status") == "failed"]),
                    "execution_time": (
                        (
                            completed_workflow.completed_at - completed_workflow.started_at
                        ).total_seconds()
                        if completed_workflow.completed_at and completed_workflow.started_at
                        else None
                    ),
                }
            )

            # Async retry escalation seam: the workflow's own success signal
            # says this sync attempt failed terminally (task-level retries,
            # alternate agents, and fallbacks are already exhausted by the
            # resilient executor). Gate and, when allowed, convert the
            # failure into a background retry chain -- the caller receives
            # the fixed escalation message as this turn's terminal content
            # instead of the failure.
            _workflow_status_value = (
                completed_workflow.status.value
                if hasattr(completed_workflow.status, "value")
                else str(completed_workflow.status)
            )
            if _workflow_status_value == "failed":
                _failure_texts = [
                    t.get("error", "unknown error")
                    for t in task_results
                    if t.get("status") == "failed"
                ]
                escalation_response = await self.retry_escalation.maybe_escalate(
                    request_id,
                    user_id=user_id,
                    session_id=session_id,
                    original_message=None,  # tracker holds the raw user text
                    error_text="; ".join(_failure_texts) or "workflow failed",
                    failed_workflow=completed_workflow,
                    metadata=final_response.metadata,
                )
                if escalation_response is not None:
                    if is_streaming:
                        # Deterministic protocol text as the terminal
                        # completed event -- never persona/LLM-styled.
                        streaming.stream(
                            "completed",
                            escalation_response.content,
                            stage="final",
                            workflow_id=workflow_id,
                            escalated=True,
                            request_id=request_id,
                        )
                    if original_parallel_setting is not None:
                        self.workflow_executor.config.behavior.enable_parallel_execution = (
                            original_parallel_setting
                        )
                        original_parallel_setting = None
                    return escalation_response

            # Emit streaming completion event if streaming is enabled
            if is_streaming:
                # Event 10: COMMENTED OUT - not informative finalizing event
                # streaming.stream(
                #     "finalizing",
                #     "Preparing final response...",
                #     stage="workflow_complete",
                #     workflow_id=workflow_id
                # )
                # Emit the completed event with the actual final content
                streaming.stream(
                    "completed", final_response.content, stage="final", workflow_id=workflow_id
                )

            observability.observe(
                event_type=observability.ConversationEvents.OVERLORD_ROUTING_COMPLETED,
                level=observability.EventLevel.INFO,
                data={
                    "workflow_id": workflow_id,
                    "status": (
                        completed_workflow.status.value
                        if hasattr(completed_workflow.status, "value")
                        else str(completed_workflow.status)
                    ),
                    "task_results": len(task_results),
                },
                description=f"Workflow {workflow_id} execution complete",
            )

            # Restore original parallel execution setting if it was changed for SOP workflow
            if original_parallel_setting is not None:
                self.workflow_executor.config.behavior.enable_parallel_execution = (
                    original_parallel_setting
                )

            return final_response

        except Exception as e:
            observability.observe(
                event_type=observability.ConversationEvents.OVERLORD_ROUTING_FAILED,
                level=observability.EventLevel.ERROR,
                data={
                    "workflow_id": workflow_id,
                    "error": str(e),
                    "user_id": user_id,
                },
                description=f"Error executing workflow {workflow_id}: {str(e)}",
            )

            # Async retry escalation seam (exception path): same gate as the
            # failed-workflow branch above. Cooperative cancellations are a
            # user decision, never a failure -- they bypass the gate
            # entirely (asyncio.CancelledError is BaseException and never
            # reaches this handler).
            escalation_response = None
            if not isinstance(e, RequestCancelledException):
                escalation_response = await self.retry_escalation.maybe_escalate(
                    request_id,
                    user_id=user_id,
                    session_id=session_id,
                    original_message=None,  # tracker holds the raw user text
                    error_text=str(e),
                    failed_workflow=workflow,
                )
            if escalation_response is not None:
                if is_streaming:
                    streaming.stream(
                        "completed",
                        escalation_response.content,
                        stage="final",
                        workflow_id=workflow_id,
                        escalated=True,
                        request_id=request_id,
                    )
                return escalation_response

            return MuxiResponse(
                role="assistant",
                content=(
                    f"I encountered an error while executing the workflow: {str(e)}. "
                    "Please try again or simplify your request."
                ),
                metadata={
                    "workflow_id": workflow_id,
                    "error": str(e),
                    "workflow_status": "failed",
                },
            )

        finally:
            # Restore original parallel execution setting if it was changed for SOP workflow
            if original_parallel_setting is not None:
                self.workflow_executor.config.behavior.enable_parallel_execution = (
                    original_parallel_setting
                )

            # Move workflow to history and update metrics
            completed_workflow = self.workflow_manager.get_active_workflow(workflow_id)
            if completed_workflow:
                self.workflow_manager.complete_workflow(workflow_id, completed_workflow)

    async def _execute_workflow_streaming(
        self,
        workflow: Workflow,
        message: str,
        user_id: str,
        session_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> AsyncGenerator[str, None]:
        """
        Execute a workflow with streaming progress updates.

        This method streams real-time updates as the workflow progresses,
        showing which tasks are being executed and their results.

        Args:
            workflow: Workflow to execute
            message: The user's original message
            user_id: User identifier
            session_id: Optional session identifier
            request_id: Optional request identifier

        Yields:
            Progress updates and partial results as strings
        """
        # Validate inputs (redundant but ensures safety)
        self._validate_workflow_inputs(message, user_id, session_id, request_id)
        self._validate_workflow_object(workflow)

        workflow_id = workflow.id

        # Track workflow in active workflows
        self.workflow_manager.track_workflow(workflow, user_id)

        try:
            # Yield initial workflow information
            yield f"🔄 Starting workflow: {workflow_id}\n"
            yield f"📋 Total tasks: {len(workflow.tasks)}\n\n"

            # Track completed content for final synthesis
            completed_tasks = []

            # Setup streaming progress callback
            def streaming_progress_callback(
                wf_id: str, wf: Any, task_update: Optional[Dict[str, Any]] = None
            ):
                """Callback that queues progress updates for streaming."""
                if wf_id == workflow_id and task_update:
                    # Queue the update for streaming
                    progress_queue.put_nowait(task_update)

            # Create a queue for progress updates
            import asyncio

            progress_queue = asyncio.Queue()

            # Build execution context
            execution_context = {
                "user_id": user_id,
                "session_id": session_id,
                "request_id": request_id,
                "original_message": message,
            }

            # Check if this is an SOP workflow and force sequential execution
            is_sop_workflow = False
            if workflow.tasks:
                tasks_with_deps = [t for t in workflow.tasks.values() if t.dependencies]
                if tasks_with_deps:
                    is_sop_workflow = len(tasks_with_deps) >= len(workflow.tasks) - 1

            if is_sop_workflow:
                original_parallel_setting = (
                    self.workflow_executor.config.behavior.enable_parallel_execution
                )
                self.workflow_executor.config.behavior.enable_parallel_execution = False
            else:
                original_parallel_setting = None

            # Start workflow execution in background
            execution_task = asyncio.create_task(
                self.workflow_executor.execute_workflow_streaming(
                    workflow,
                    context=execution_context,
                    progress_callback=streaming_progress_callback,
                )
            )

            # Stream progress updates while workflow executes
            workflow_complete = False
            while not workflow_complete or not progress_queue.empty():
                try:
                    # Wait for progress update with timeout
                    update = await asyncio.wait_for(progress_queue.get(), timeout=0.5)

                    # Format and yield the update
                    if update.get("type") == "task_started":
                        task_id = update.get("task_id")
                        agent_id = update.get("agent_id")
                        description = update.get("description", "")
                        yield f"\n🚀 Starting Task [{task_id}] - {description}\n"
                        if agent_id:
                            yield f"   Agent: {agent_id}\n"

                    elif update.get("type") == "task_progress":
                        task_id = update.get("task_id")
                        progress = update.get("progress", "")
                        yield f"   ⏳ {progress}\n"

                    elif update.get("type") == "task_completed":
                        task_id = update.get("task_id")
                        status = update.get("status", "unknown")
                        outputs = update.get("outputs", {})

                        if status == "completed":
                            yield f"   ✅ Task [{task_id}] completed\n"
                            # Store for final synthesis
                            completed_tasks.append(
                                {
                                    "task_id": task_id,
                                    "description": update.get("description", ""),
                                    "outputs": outputs,
                                    "status": "completed",
                                }
                            )
                            # Yield task outputs if available
                            if outputs and isinstance(outputs, dict):
                                for key, value in outputs.items():
                                    if isinstance(value, str) and len(value) > 100:
                                        # Truncate long outputs
                                        yield f"      {key}: {value[:100]}...\n"
                                    else:
                                        yield f"      {key}: {value}\n"
                        else:
                            yield f"   ❌ Task [{task_id}] failed: {update.get('error', 'Unknown error')}\n"
                            completed_tasks.append(
                                {
                                    "task_id": task_id,
                                    "description": update.get("description", ""),
                                    "error": update.get("error", "Unknown error"),
                                    "status": "failed",
                                }
                            )

                    elif update.get("type") == "workflow_completed":
                        workflow_complete = True
                        yield "\n✨ Workflow completed!\n"

                except asyncio.TimeoutError:
                    # Check if execution is done
                    if execution_task.done():
                        workflow_complete = True
                        # Check for any exception
                        try:
                            completed_workflow = await execution_task
                        except Exception as e:
                            yield f"\n❌ Workflow failed: {str(e)}\n"
                            return

            # Get the completed workflow
            if not execution_task.done():
                completed_workflow = await execution_task
            else:
                completed_workflow = execution_task.result()

            # Synthesize final summary
            yield "\n📊 Final Summary:\n"
            yield "━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"

            # Synthesize results into coherent response
            if completed_tasks:
                final_response = await self._synthesize_workflow_results(
                    completed_tasks, message, workflow
                )

                # Stream the synthesized response
                if hasattr(final_response, "content"):
                    content = final_response.content
                    if isinstance(content, str):
                        # Stream in chunks for better UX
                        chunk_size = 100
                        for i in range(0, len(content), chunk_size):
                            yield content[i : i + chunk_size]
                            await asyncio.sleep(0.01)  # Small delay for smooth streaming
                    else:
                        yield str(content)
                else:
                    yield str(final_response)

            # Final metrics
            completed_count = len([t for t in completed_tasks if t.get("status") == "completed"])
            failed_count = len([t for t in completed_tasks if t.get("status") == "failed"])

            yield "\n\n📈 Execution Stats:\n"
            yield f"   - Total tasks: {len(workflow.tasks)}\n"
            yield f"   - Completed: {completed_count}\n"
            yield f"   - Failed: {failed_count}\n"

            if hasattr(completed_workflow, "completed_at") and hasattr(
                completed_workflow, "started_at"
            ):
                if completed_workflow.completed_at and completed_workflow.started_at:
                    execution_time = (
                        completed_workflow.completed_at - completed_workflow.started_at
                    ).total_seconds()
                    yield f"   - Execution time: {execution_time:.2f}s\n"

        except Exception as e:
            # Stream error to user
            yield f"\n❌ Error executing workflow: {str(e)}\n"

            observability.observe(
                event_type=observability.ConversationEvents.OVERLORD_ROUTING_FAILED,
                level=observability.EventLevel.ERROR,
                data={
                    "workflow_id": workflow_id,
                    "error": str(e),
                    "user_id": user_id,
                    "streaming": True,
                },
                description=f"Error in streaming workflow execution: {str(e)}",
            )

        finally:
            # Restore original parallel execution setting if it was changed for SOP workflow
            if original_parallel_setting is not None:
                self.workflow_executor.config.behavior.enable_parallel_execution = (
                    original_parallel_setting
                )

            # Move workflow to history and update metrics
            completed_workflow = self.workflow_manager.get_active_workflow(workflow_id)
            if completed_workflow:
                self.workflow_manager.complete_workflow(workflow_id, completed_workflow)

    async def _synthesize_workflow_results(
        self,
        task_results: List[Dict[str, Any]],
        original_request: str,
        workflow: Workflow,
    ) -> MuxiResponse:
        """
        Synthesize task results into a coherent final response.

        This method takes the outputs from all workflow tasks and combines them
        into a unified response that addresses the user's original request.

        Args:
            task_results: List of task results with outputs
            original_request: User's original request
            workflow: The executed workflow

        Returns:
            MuxiResponse with synthesized content
        """
        # Validate inputs
        if not isinstance(task_results, list):
            raise ValueError("Task results must be a list")
        if not original_request or not isinstance(original_request, str):
            raise ValueError("Original request must be a non-empty string")
        self._validate_workflow_object(workflow)

        try:
            # Check if we have any successful results
            successful_results = [r for r in task_results if r.get("status") == "completed"]

            # When the SOP sets synthesis: false, return the last successful
            # task's raw output directly instead of re-processing through LLM.
            if workflow.skip_synthesis and successful_results:
                last_result = successful_results[-1]
                raw_output = last_result.get("outputs", {})
                if isinstance(raw_output, dict):
                    # _parse_task_response wraps content under {"main": {"result": "..."}}
                    content = (
                        raw_output.get("main", {}).get("result")
                        or raw_output.get("content")
                        or str(raw_output)
                    )
                else:
                    content = str(raw_output)
                return MuxiResponse(
                    role="assistant",
                    content=content,
                    metadata={"synthesis_method": "skipped_per_sop"},
                )

            if not successful_results:
                # All tasks failed
                failed_tasks = [r for r in task_results if r.get("status") == "failed"]
                error_summary = "\n".join(
                    [
                        f"- {task.get('description', 'Task')}: {task.get('error', 'Unknown error')}"
                        for task in failed_tasks
                    ]
                )

                return MuxiResponse(
                    role="assistant",
                    content=(
                        f"I encountered errors while processing your request. "
                        f"Here's what went wrong:\n\n{error_summary}\n\n"
                        f"Please try rephrasing your request or breaking it into smaller parts."
                    ),
                    metadata={"synthesis_method": "error_summary"},
                )

            # Deterministic consolidation: no LLM call for this part.
            # ``_apply_persona`` below absorbs the structured input directly
            # and writes the user-facing prose in one call.
            consolidated = self._consolidate_workflow_results(
                successful_results, task_results, workflow
            )
            observability.observe(
                event_type=observability.ConversationEvents.AGENT_PLANNING,
                level=observability.EventLevel.INFO,
                data={
                    "phase": "synthesis_skipped",
                    "reason": "deterministic_consolidator",
                    "successful_count": len(successful_results),
                    "failed_count": len([r for r in task_results if r.get("status") == "failed"]),
                    "workflow_id": workflow.id,
                },
                description=(
                    f"Workflow {workflow.id} synthesis skipped "
                    f"(deterministic_consolidator: {len(successful_results)} successful)"
                ),
            )
            return MuxiResponse(
                role="assistant",
                content=await self._apply_persona(
                    consolidated, original_request, max_tokens=self._WORKFLOW_ANSWER_TOKENS
                ),
                metadata={"synthesis_method": "deterministic_consolidator"},
            )

        except Exception as e:
            observability.observe(
                event_type=observability.ConversationEvents.DOCUMENT_PROCESSING_FAILED,
                level=observability.EventLevel.ERROR,
                data={"error": str(e), "workflow_id": workflow.id},
                description=f"Error synthesizing workflow results: {str(e)}",
            )

            # Emergency fallback
            return MuxiResponse(
                role="assistant",
                content=(
                    f"I completed the workflow with {len(successful_results)} successful tasks, "
                    f"but encountered an error while preparing the final response. "
                    f"The tasks were completed successfully, but I couldn't synthesize the results properly."
                ),
                metadata={"synthesis_method": "emergency_fallback", "error": str(e)},
            )

    # Synthesis-prompt budgets. Per-task caps the body excerpt of any
    # single task; total caps the cumulative body bytes across all tasks
    # so a 200-task workflow can't blow the overlord LLM's context window.
    # Static template (descriptions, instructions, hints) is not counted.
    _SYNTHESIS_PER_TASK_BUDGET: int = 2_000
    _SYNTHESIS_TOTAL_BUDGET: int = 20_000
    # Room for the answer of a workflow, which can be a full report.
    _WORKFLOW_ANSWER_TOKENS: int = 8_000

    def _render_task_body(self, outputs: Dict[str, Any], budget: int) -> Tuple[str, str, str]:
        """Render a single task's outputs for the synthesis prompt.

        The workflow executor (``WorkflowExecutor._parse_task_response``)
        wraps every agent response under ``outputs["main"]["result"]``;
        for non-Linear flows that prose is the *only* meaningful payload
        in the dict. The previous prompt builder ignored ``main.result``
        and relied solely on regex extraction from ``str(outputs)``,
        which silently dropped GitHub issue URLs, file paths, and the
        agent's conversational synthesis.

        Returns a triple ``(body, hints, artifacts)``:

        * ``body`` — excerpt of ``outputs["main"]["result"]``. Strings
          are truncated to ``budget`` chars with a ``[...truncated, N
          chars omitted]`` marker. Dict values render as ``key: value``
          lines so the LLM can read them naturally instead of seeing
          ``str(dict)`` syntax inline.
        * ``hints`` — output of ``_extract_key_outcomes`` (regex hits
          for Linear MX-IDs / URLs and the legacy flat-shape fields).
          Kept as a supplementary signal because the regex is free and
          surfaces the most actionable IDs.
        * ``artifacts`` — comma-separated filenames pulled from
          ``outputs["artifacts"]["result"]`` so the LLM can mention
          attachments by name.
        """
        if not isinstance(outputs, dict):
            return "", "", ""

        # 1. Body — drawn from outputs["main"]["result"]
        body = ""
        main = outputs.get("main")
        if isinstance(main, dict):
            result = main.get("result")
            if isinstance(result, str):
                body = result.strip()
            elif isinstance(result, dict):
                lines = []
                for k, v in result.items():
                    if v is None or v == "":
                        continue
                    lines.append(f"{k}: {v}")
                body = "\n".join(lines)
            elif result is not None:
                body = str(result).strip()

        if budget > 0 and len(body) > budget:
            omitted = len(body) - budget
            body = body[:budget] + f"\n[...truncated, {omitted} chars omitted]"
        elif budget == 0:
            body = ""

        # 2. Hints — regex/flat-shape extraction kept as supplementary
        hints = self._extract_key_outcomes(outputs, "")

        # 3. Artifacts — filenames the user may want to reference
        artifact_names: List[str] = []
        artifacts_dict = outputs.get("artifacts")
        if isinstance(artifacts_dict, dict):
            artifact_list = artifacts_dict.get("result", [])
            if isinstance(artifact_list, list):
                for a in artifact_list:
                    name: Any = None
                    if isinstance(a, dict):
                        name = a.get("filename") or a.get("name")
                    else:
                        name = getattr(a, "filename", None) or getattr(a, "name", None)
                    if name:
                        artifact_names.append(str(name))
        artifacts = ", ".join(artifact_names)

        return body, hints, artifacts

    def _consolidate_workflow_results(
        self,
        successful_results: List[Dict[str, Any]],
        all_results: List[Dict[str, Any]],
        workflow: Optional[Workflow] = None,
    ) -> str:
        """Render workflow task results as a deterministic structured string.

        The output is consumed downstream by ``_apply_persona``, which is
        the single LLM pass on the way back to the user. No LLM call
        here. Per-task and total byte budgets are enforced via
        ``_render_task_body`` so a 200-task workflow can't blow the
        persona model's context window. With ``workflow``, tasks that no
        other task builds on share the rest of the total: they hold the end
        results, such as the report itself.

        Output format::

            ### Task 1: <description>
            Result: <body excerpt>
            Key Outcomes: <regex hints>
            Files Attached: <artifact filenames>

            ### Task 2: <description>
            ...

            ### Failed Tasks:
            - <description>: <error>
        """
        parts: List[str] = []
        needed_by_others = {
            dependency
            for task in (workflow.tasks.values() if workflow else ())
            for dependency in task.dependencies
        }
        is_final = [
            bool(workflow) and result.get("task_id") not in needed_by_others
            for result in successful_results
        ]
        per_step = self._SYNTHESIS_PER_TASK_BUDGET
        if any(is_final) and not all(is_final):
            # Many steps must not use up the space of the end results
            steps = is_final.count(False)
            per_step = min(per_step, self._SYNTHESIS_TOTAL_BUDGET // 2 // steps)

        consumed = 0
        for i, result in enumerate(successful_results, 1):
            task_desc = result.get("description", "Unknown task")
            outputs = result.get("outputs", {})

            remaining = max(0, self._SYNTHESIS_TOTAL_BUDGET - consumed)
            if is_final[i - 1]:
                finals_left = sum(is_final[i - 1 :])
                steps_left = len(is_final) - i + 1 - finals_left
                per_task = (remaining - steps_left * per_step) // finals_left
            else:
                per_task = min(per_step, remaining)

            body, hints, artifacts = self._render_task_body(outputs, per_task)

            section: List[str] = [f"### Task {i}: {task_desc}"]

            if body:
                section.append(f"Result: {body}")
                consumed += len(body)
            elif not hints and not artifacts:
                # Nothing useful to render — preserve a per-task signal
                # so the persona model still acknowledges the task.
                section.append("Status: Completed successfully")

            if hints:
                section.append(f"Key Outcomes: {hints}")
            if artifacts:
                section.append(f"Files Attached: {artifacts}")

            parts.append("\n".join(section))

        failed_tasks = [r for r in all_results if r.get("status") == "failed"]
        if failed_tasks:
            failed_lines: List[str] = ["### Failed Tasks:"]
            for task in failed_tasks:
                failed_lines.append(
                    f"- {task.get('description', 'Task')}: " f"{task.get('error', 'Unknown error')}"
                )
            parts.append("\n".join(failed_lines))

        return "\n\n".join(parts)

    def _extract_key_outcomes(self, outputs: Dict[str, Any], task_description: str) -> str:
        """
        Extract only key actionable outcomes from task outputs.

        This method looks for specific patterns like issue IDs, URLs, document titles,
        etc. rather than including all the raw content.

        Args:
            outputs: Task outputs dictionary
            task_description: Description of the task for context

        Returns:
            String with key outcomes or empty string if none found
        """
        key_items = []

        # Convert outputs to string for pattern matching if needed
        output_str = str(outputs) if outputs else ""

        # Look for Linear issue patterns (MX-123 format)
        import re

        linear_pattern = r"MX-\d+"
        linear_matches = re.findall(linear_pattern, output_str)
        if linear_matches:
            key_items.append(f"Linear issues: {', '.join(set(linear_matches))}")

        # Look for URLs (especially Linear URLs)
        url_pattern = r'https?://[^\s<>"{}|\\^`\[\]]+linear[^\s<>"{}|\\^`\[\]]*'
        url_matches = re.findall(url_pattern, output_str, re.IGNORECASE)
        if url_matches:
            # Just include first URL to keep it concise
            key_items.append(f"URL: {url_matches[0]}")

        # Check for specific outcome fields in outputs dict
        if isinstance(outputs, dict):
            # Common outcome fields to check
            outcome_fields = [
                "issue_id",
                "issue_url",
                "document_id",
                "file_path",
                "created_id",
                "updated_id",
                "ticket_id",
                "pr_url",
                "issue_number",
                "pull_request",
                "artifact_id",
            ]

            for field in outcome_fields:
                if field in outputs and outputs[field]:
                    # Capitalize and format the field name nicely
                    field_name = field.replace("_", " ").title()
                    key_items.append(f"{field_name}: {outputs[field]}")

            # Check for creation confirmations
            if outputs.get("created") or outputs.get("success"):
                if "linear" in task_description.lower():
                    key_items.append("Linear issue created successfully")
                elif "document" in task_description.lower():
                    key_items.append("Document created successfully")
                elif "file" in task_description.lower():
                    key_items.append("File created successfully")

        # If we found key items, join them; otherwise return empty string
        return "; ".join(key_items) if key_items else ""

    # ===================================================================
    # VALIDATION METHODS FOR TYPE SAFETY
    # ===================================================================

    def _validate_workflow_inputs(
        self,
        message: str,
        user_id: str,
        session_id: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> None:
        """
        Validate inputs for workflow processing.

        Args:
            message: User message to process
            user_id: User identifier
            session_id: Optional session identifier
            request_id: Optional request identifier

        Raises:
            ValueError: If inputs are invalid
        """
        if not message or not isinstance(message, str):
            raise ValueError("Message must be a non-empty string")

        if not user_id or not isinstance(user_id, str):
            raise ValueError("User ID must be a non-empty string")

        if session_id is not None and not isinstance(session_id, str):
            raise ValueError("Session ID must be a string if provided")

        if request_id is not None and not isinstance(request_id, str):
            raise ValueError("Request ID must be a string if provided")

    def _validate_workflow_analysis(self, analysis: RequestAnalysis) -> None:
        """
        Validate workflow analysis results.

        Args:
            analysis: Request analysis results

        Raises:
            ValueError: If analysis is invalid
        """
        if not isinstance(analysis, RequestAnalysis):
            raise ValueError("Analysis must be a RequestAnalysis instance")

        if not (1.0 <= analysis.complexity_score <= 10.0):
            raise ValueError("Complexity score must be between 1.0 and 10.0")

        if not analysis.required_capabilities:
            raise ValueError("Analysis must include required capabilities")

    def _validate_workflow_object(self, workflow: Workflow) -> None:
        """
        Validate workflow object integrity.

        Args:
            workflow: Workflow to validate

        Raises:
            ValueError: If workflow is invalid
        """
        if not isinstance(workflow, Workflow):
            raise ValueError("Workflow must be a Workflow instance")

        if not workflow.id:
            raise ValueError("Workflow must have an ID")

        if not workflow.tasks:
            raise ValueError("Workflow must have at least one task")

        # Validate task dependencies
        task_ids = set(workflow.tasks.keys())
        for task in workflow.tasks.values():
            for dep_id in task.dependencies:
                if dep_id not in task_ids:
                    raise ValueError(f"Task {task.id} has invalid dependency: {dep_id}")

    async def _check_agent_clarification_request(
        self, agent_response: MuxiResponse, user_id: Any
    ) -> Optional[Dict[str, Any]]:
        """
        Check if agent response contains a clarification request.

        Args:
            agent_response: The response from the agent
            user_id: User identifier

        Returns:
            Clarification request metadata if found, None otherwise
        """
        try:
            # Check if response has clarification metadata
            if not hasattr(agent_response, "metadata") or not agent_response.metadata:
                return None

            metadata = agent_response.metadata
            if not isinstance(metadata, dict):
                return None

            # Check for agent clarification request structure
            if (
                metadata.get("needs_clarification")
                and metadata.get("clarification_type") == "information_request"
            ):
                return metadata

            return None

        except Exception as e:
            # Log error but don't block processing
            observability.observe(
                event_type=observability.ErrorEvents.OVERLORD_PROCESSING_ERROR,
                level=observability.EventLevel.WARNING,
                data={
                    "error": str(e),
                    "phase": "agent_clarification_check",
                },
                description=f"Error checking agent clarification request: {str(e)}",
            )
            return None

    async def _handle_agent_clarification_request(
        self,
        clarification_metadata: Dict[str, Any],
        agent_response: MuxiResponse,
        original_message: str,
        agent_name: str,
        user_id: Any,
    ) -> MuxiResponse:
        """
        Handle agent clarification request by converting it to user clarification.

        Args:
            clarification_metadata: The clarification request from agent
            agent_response: Original agent response
            original_message: User's original message
            agent_name: Name of the agent requesting clarification
            user_id: External user ID

        Returns:
            MuxiResponse with clarification question for user
        """
        try:
            # Extract required information from agent request
            required_info = clarification_metadata.get("required_info", {})
            agent_reasoning = clarification_metadata.get("agent_reasoning", "")

            # Generate clarification question for user
            clarification_question = await self._generate_user_clarification_question(
                required_info, agent_reasoning, agent_response.content
            )

            # Create clarification response
            clarification_response = MuxiResponse(
                role="assistant",
                content=clarification_question,
                metadata={
                    "requires_clarification": True,
                    "clarification_source": "agent_request",
                    "agent_name": agent_name,
                    "original_agent_response": agent_response.content,
                    "required_info": required_info,
                    "agent_reasoning": agent_reasoning,
                    "original_message": original_message,
                },
            )

            # Emit clarification event
            observability.observe(
                event_type=observability.ConversationEvents.CLARIFICATION_REQUEST_GENERATED,
                level=observability.EventLevel.INFO,
                data={
                    "agent_name": agent_name,
                    "required_info_categories": list(required_info.keys()),
                    "clarification_source": "agent_request",
                },
                description=f"Agent {agent_name} requested clarification from user",
            )

            return clarification_response

        except Exception as e:
            # Log error and return original response
            observability.observe(
                event_type=observability.ConversationEvents.CLARIFICATION_FAILED,
                level=observability.EventLevel.ERROR,
                data={
                    "error": str(e),
                    "agent_name": agent_name,
                },
                description=f"Failed to handle agent clarification request: {str(e)}",
            )

            # Return original agent response if clarification handling fails
            return agent_response

    async def _generate_user_clarification_question(
        self, required_info: Dict[str, str], agent_reasoning: str, original_agent_response: str
    ) -> str:
        """
        Generate a user-friendly clarification question from agent requirements.

        Args:
            required_info: Dictionary of required information categories and questions
            agent_reasoning: Agent's reasoning for needing clarification
            original_agent_response: The agent's original response

        Returns:
            Formatted clarification question for the user
        """
        if not required_info:
            return (
                "I need some additional information to help you better. "
                "Could you provide more details?"
            )

        # Create introduction
        intro = (
            "I'd like to help you with that! To provide the most accurate response, "
            "I need some additional information:"
        )

        # Format questions
        questions = []
        for category, question in required_info.items():
            # Ensure question ends with question mark
            if not question.endswith("?"):
                question += "?"
            questions.append(f"• {question}")

        # Combine parts
        clarification_parts = [intro]
        clarification_parts.extend(questions)

        # Add reasoning if provided
        if agent_reasoning:
            clarification_parts.append(f"\n{agent_reasoning}")

        return "\n\n".join(clarification_parts)

    async def process_agent_clarification_response(
        self,
        clarification_response: str,
        clarification_metadata: Dict[str, Any],
        user_id: Any = None,
    ) -> MuxiResponse:
        """
        Process user's response to agent clarification request.

        Args:
            clarification_response: User's response to clarification questions
            clarification_metadata: Original clarification metadata
            user_id: User identifier

        Returns:
            Final response after re-processing with clarification
        """
        try:
            # Extract original context
            original_message = clarification_metadata.get("original_message", "")
            agent_name = clarification_metadata.get("agent_name")

            # Check if this is a credential clarification response
            clarification_override_message: Optional[str] = None

            if self.clarification and user_id:
                clarification_request_id = (
                    clarification_metadata.get("clarification_request_id")
                    or clarification_metadata.get("request_id")
                    or clarification_metadata.get("original_request_id")
                )
                session_id = clarification_metadata.get("session_id")

                if not clarification_request_id and session_id:
                    pending_clarification = await self._get_pending_clarification(session_id)
                    if pending_clarification:
                        clarification_request_id = pending_clarification.get("request_id")

                clarification_state = (
                    await self.clarification.get_state(clarification_request_id)
                    if clarification_request_id
                    else None
                )

                if clarification_state and clarification_state.get("mode") == "credential":
                    clarification_result = await self.clarification.handle_response(
                        clarification_request_id, clarification_response
                    )

                    if clarification_result.action == "clarify" and clarification_result.question:
                        follow_up_question = await self._apply_persona(
                            clarification_result.question, original_message
                        )
                        return MuxiResponse(
                            role="assistant",
                            content=follow_up_question,
                            metadata={
                                "requires_clarification": True,
                                "clarification_source": "agent_request",
                                "agent_name": agent_name,
                                "original_agent_response": clarification_metadata.get(
                                    "original_agent_response"
                                ),
                                "required_info": clarification_metadata.get("required_info", {}),
                                "agent_reasoning": clarification_metadata.get(
                                    "agent_reasoning", ""
                                ),
                                "original_message": original_message,
                                "request_id": clarification_request_id,
                                "clarification_type": "credential",
                            },
                        )

                    context = clarification_result.context or {}
                    selected_account = context.get("selected_account")
                    service = (
                        context.get("mcp_service") or clarification_state.get("service") or ""
                    ).lower()

                    if (
                        selected_account
                        and service
                        and self.credential_resolver
                        and self.mcp_service
                    ):
                        try:
                            resolved_credentials = await self.credential_resolver.resolve(
                                str(user_id), service
                            )
                            matching_credential = None
                            if isinstance(resolved_credentials, list):
                                matching_credential = next(
                                    (
                                        cred
                                        for cred in resolved_credentials
                                        if cred.get("name") == selected_account
                                    ),
                                    None,
                                )

                            if matching_credential:
                                credential_payload = matching_credential.get(
                                    "credential_data"
                                ) or matching_credential.get("credentials")
                                if credential_payload:
                                    server_id = None
                                    for candidate_id, config in self.mcp_service.servers.items():
                                        if (
                                            config.get("uses_user_credentials")
                                            and service in candidate_id.lower()
                                        ):
                                            server_id = candidate_id
                                            break

                                    if server_id:
                                        user_cache = self.mcp_service.user_credentials.setdefault(
                                            server_id, {}
                                        )
                                        auth_template = self.mcp_service.servers.get(
                                            server_id, {}
                                        ).get("auth", {})
                                        if auth_template:
                                            resolved_auth = (
                                                self.mcp_service._replace_credential_in_auth(
                                                    auth_template, credential_payload
                                                )
                                            )
                                        else:
                                            if isinstance(credential_payload, dict):
                                                token_value = credential_payload.get(
                                                    "token"
                                                ) or credential_payload.get("value")
                                            else:
                                                token_value = credential_payload
                                            resolved_auth = {
                                                "type": "bearer",
                                                "token": token_value,
                                            }
                                        user_cache[str(user_id)] = resolved_auth
                        except Exception as credential_error:
                            observability.observe(
                                event_type=observability.ErrorEvents.INTERNAL_ERROR,
                                level=observability.EventLevel.WARNING,
                                data={
                                    "error": str(credential_error),
                                    "service": service,
                                    "selected_account": selected_account,
                                },
                                description="Failed to cache credential selection after clarification",
                            )

                    if clarification_result.request:
                        clarification_override_message = clarification_result.request

            # Enhance original message with clarification response
            if clarification_override_message:
                enhanced_message = clarification_override_message
            else:
                enhanced_message = (
                    f"{original_message}\n\nAdditional context: {clarification_response}"
                )

            # Re-process with enhanced message. ``enhanced_message`` here is bare text
            # (original + appended clarification response), not marker-wrapped — pass it
            # as both ``message`` and ``original_message`` so observability emits read
            # the user-readable string.
            result = await self._process_sync_chat(
                enhanced_message,
                agent_name,
                user_id,
                original_message=enhanced_message,
            )

            # Emit completion event
            observability.observe(
                event_type=observability.ConversationEvents.CLARIFICATION_COMPLETED,
                level=observability.EventLevel.INFO,
                data={
                    "agent_name": agent_name,
                    "clarification_source": "agent_request",
                },
                description=f"Agent clarification completed for {agent_name}",
            )

            return result

        except Exception as e:
            # Log error and return error response
            observability.observe(
                event_type=observability.ConversationEvents.CLARIFICATION_FAILED,
                level=observability.EventLevel.ERROR,
                data={
                    "error": str(e),
                },
                description=f"Failed to process agent clarification response: {str(e)}",
            )

            return MuxiResponse(
                role="assistant",
                content=(
                    "I apologize, but I encountered an error processing your additional "
                    "information. Please try again."
                ),
            )

    async def handle_missing_credential(
        self, service: str, user_id: str, context: Optional[Dict[str, Any]] = None
    ) -> Optional[ClarificationRequest]:
        """
        Handle missing credential by generating a clarification request.

        This method is called when a MissingCredentialError is raised during
        tool execution. It generates an appropriate clarification request that
        can be presented to the user.

        Args:
            service: The service name that requires credentials (e.g., "github")
            user_id: The user ID who needs to provide credentials
            context: Optional context about why the credential is needed

        Returns:
            ClarificationRequest or None if clarification is disabled
        """
        try:
            # Check if clarification is enabled
            if not self.clarification_config or not self.clarification_config.enabled:
                observability.observe(
                    event_type=observability.ConversationEvents.CLARIFICATION_SKIPPED,
                    level=observability.EventLevel.INFO,
                    data={
                        "service": service,
                        "user_id": user_id,
                        "reason": "clarification_disabled",
                    },
                    description="Clarification disabled - cannot request missing credential",
                )
                return None

            # Generate clarification request (the standalone credential
            # clarification handler was folded into overlord/clarification.py
            # when the unified clarification system landed)
            clarification_request = build_credential_clarification_request(
                service=service, user_id=user_id, agent_id="system", context=context
            )

            # Store the clarification request for this user/session
            # This allows us to handle the response when it comes back
            session_id = context.get("session_id") if context else None
            if session_id:
                # Get request_id from context if available
                request_id = context.get("request_id") if context else None

                pending_data = {
                    "type": "credential",
                    "service": service,
                    "user_id": user_id,
                    "request": clarification_request,
                    "timestamp": time.time(),
                }

                # Add request_id if available for multi-turn clarification support
                if request_id:
                    pending_data["request_id"] = request_id

                self._set_pending_clarification(session_id, pending_data)

            observability.observe(
                event_type=observability.ConversationEvents.CLARIFICATION_REQUEST_SENT,
                level=observability.EventLevel.INFO,
                data={
                    "clarification_type": "credential",
                    "service": service,
                    "user_id": user_id,
                    "has_context": bool(context),
                },
                description=f"Requesting {service} credentials from user",
            )

            return clarification_request

        except Exception as e:
            observability.observe(
                event_type=observability.ErrorEvents.INTERNAL_ERROR,
                level=observability.EventLevel.ERROR,
                data={"service": service, "user_id": user_id, "error": str(e)},
                description=f"Failed to generate credential clarification: {str(e)}",
            )
            return None

    async def process_credential_clarification_response(
        self,
        response: ClarificationResponse,
        service: str,
        user_id: str,
        session_id: Optional[str] = None,
    ) -> bool:
        """
        Process a user's response to a credential clarification request.

        Args:
            response: The clarification response from the user
            service: The service the credential is for
            user_id: The user providing the credential
            session_id: Optional session ID

        Returns:
            True if credential was successfully stored, False otherwise
        """
        try:
            # Get the pending clarification info
            clarification_info = (
                await self._get_pending_clarification(session_id) if session_id else None
            )
            if clarification_info:
                if (
                    clarification_info.get("type") == "credential"
                    and clarification_info.get("service") == service
                ):
                    # Parse the credential from the response
                    credential_data = parse_credential_clarification_response(response, service)

                    if credential_data and self.credential_resolver:
                        # Validate credential data structure before storing
                        if self.credential_handler.validate_credential_data(
                            credential_data, service
                        ):
                            # Store the credential
                            await self.credential_resolver.store_credential(
                                user_id=user_id,
                                service=service,
                                credentials=credential_data,
                                mcp_service=self.mcp_service,
                            )

                            # Asynchronously update credential name with smart discovery
                            async def update_name():
                                with suppress(Exception):
                                    # Attempt to update credential name, but don't fail if it doesn't work
                                    await self.credential_resolver.update_credential_name_with_discovery(
                                        user_id=user_id,
                                        service=service,
                                        mcp_service=self.mcp_service,
                                    )

                            self._create_tracked_task(
                                update_name(), name=f"update_cred_name_{service}_{user_id}"
                            )
                        else:
                            observability.observe(
                                event_type=observability.ErrorEvents.VALIDATION_FAILED,
                                level=observability.EventLevel.ERROR,
                                data={
                                    "service": service,
                                    "user_id": user_id,
                                    "credential_keys": (
                                        list(credential_data.keys())
                                        if isinstance(credential_data, dict)
                                        else "invalid_type"
                                    ),
                                    "validation_error": "invalid_credential_structure",
                                },
                                description=f"Invalid credential data structure for {service}",
                            )
                            return False

                        # Clean up pending clarification
                        self._delete_pending_clarification(session_id)

                        observability.observe(
                            event_type=observability.ConversationEvents.CREDENTIAL_PROVIDED,
                            level=observability.EventLevel.INFO,
                            data={
                                "service": service,
                                "user_id": user_id,
                                "credential_type": (
                                    list(credential_data.keys())[0]
                                    if credential_data
                                    else "unknown"
                                ),
                                "via_clarification": True,
                                "session_id": session_id,
                            },
                            description=f"User provided {service} credentials via clarification",
                        )

                        return True

            return False

        except Exception as e:
            observability.observe(
                event_type=observability.ErrorEvents.INTERNAL_ERROR,
                level=observability.EventLevel.ERROR,
                data={"service": service, "user_id": user_id, "error": str(e)},
                description=f"Failed to process credential clarification response: {str(e)}",
            )
            return False

    async def get_async_request_status(self, request_id: str) -> Optional[Dict[str, Any]]:
        """
        Get status of an async request.

        This method provides a way to check the current status of an async request,
        including completion status, results, and any errors that occurred.

        Args:
            request_id: The unique identifier for the async request

        Returns:
            Dict with request status information, or None if request not found
        """
        try:
            request_state = await self.request_tracker.get_request(request_id)

            if request_state:
                return {
                    "request_id": request_state.id,
                    "status": request_state.status.value,
                    "start_time": request_state.start_time,
                    "end_time": request_state.end_time,
                    "result": request_state.result,
                    "error": request_state.error,
                    "processing_time": (
                        request_state.end_time - request_state.start_time
                        if request_state.end_time
                        else None
                    ),
                    "estimated_completion": request_state.estimated_completion,
                    "user_id": request_state.user_id,
                }

            return None

        except Exception as e:
            observability.observe(
                event_type=observability.ErrorEvents.RESOURCE_NOT_FOUND,
                level=observability.EventLevel.ERROR,
                data={
                    "resource_type": "async_request",
                    "resource_id": request_id,
                    "error_type": type(e).__name__,
                    "error": str(e),
                },
                description=f"Failed to get async request status: {request_id}",
            )
            return None

    # Legacy function _check_clarification_needs_async removed
    # Clarification is now handled by UnifiedClarificationSystem

    async def process_async_clarification_response(
        self, request_id: str, clarification_response: str
    ) -> bool:
        """
        Process clarification response for an async request.

        Args:
            request_id: The async request ID awaiting clarification
            clarification_response: User's response to the clarification question

        Returns:
            True if processing was successfully resumed, False otherwise
        """
        try:

            # Get the request state
            request_state = await self.request_tracker.get_request(request_id)
            if not request_state:
                # ConversationEvents.CLARIFICATION_FAILED
                return False

            if request_state.status != RequestStatus.AWAITING_CLARIFICATION:
                # ConversationEvents.CLARIFICATION_FAILED
                return False

            # Store user's clarification response in buffer memory
            try:
                await self.add_message_to_memory(
                    content=clarification_response,
                    role="user",
                    timestamp=time.time(),
                    agent_id="overlord",
                    user_id=request_state.user_id,
                    session_id=request_state.session_id,
                    request_id=request_id,
                )
            except Exception as e:
                # Log but don't fail on memory storage error
                print(f"Failed to store clarification response in buffer memory: {e}")

            # Process the clarification response
            if request_state.clarification_request_id:
                # Use unified clarification system
                result = await self.clarification.handle_response(
                    request_state.clarification_request_id, clarification_response
                )

                if result.action == "execute":
                    # Resume processing with complete parameters
                    # ConversationEvents.CLARIFICATION_COMPLETED
                    #     f"Request {request_id}: Clarification completed, resuming processing"
                    # )

                    # Update request status back to processing
                    await self.request_tracker.update_request(request_id, RequestStatus.PROCESSING)

                    # Resume processing in background with enhanced message
                    enhanced_message = (
                        f"{request_state.original_message}\n\n"
                        f"Additional context: {clarification_response}"
                    )

                    # Schedule background processing continuation
                    self._create_tracked_task(
                        self._execute_async_request(
                            request_id,
                            enhanced_message,
                            None,  # Agent already selected
                            request_state.user_id,
                        ),
                        name=f"execute_async_request_{request_id}",
                    )
                    return True

                elif result.status == ClarificationResultStatus.CONTINUE:
                    # Update stored clarification question
                    request_state.clarification_question = result.next_question

                    # Store follow-up clarification question in buffer memory
                    try:
                        await self.add_message_to_memory(
                            content=result.next_question,
                            role="assistant",
                            timestamp=time.time(),
                            agent_id="overlord",
                            user_id=request_state.user_id,
                            session_id=request_state.session_id,
                            request_id=request_id,
                        )
                    except Exception as e:
                        print(
                            f"Failed to store follow-up clarification question in buffer memory: {e}"
                        )

                    # Send new clarification via webhook
                    webhook_url = await self._get_webhook_url_for_request(request_id)
                    if webhook_url:
                        success = await self.webhook_manager.deliver_clarification(
                            webhook_url=webhook_url,
                            request_id=request_id,
                            clarification_question=result.next_question,
                            clarification_request_id=request_state.clarification_request_id,
                            original_message=request_state.original_message,
                            user_id=request_state.user_id,
                        )
                        if success:
                            observability.observe(
                                event_type=observability.ConversationEvents.CLARIFICATION_REQUEST_SENT,
                                level=observability.EventLevel.INFO,
                                data={"request_id": request_id, "type": "additional_clarification"},
                                description=f"Additional clarification question sent for request {request_id}",
                            )
                        else:
                            observability.observe(
                                event_type=observability.ConversationEvents.CLARIFICATION_FAILED,
                                level=observability.EventLevel.ERROR,
                                data={"request_id": request_id, "operation": "webhook_delivery"},
                                description=f"Failed to send additional clarification for request {request_id}",
                            )

                    return True

                else:
                    observability.observe(
                        event_type=observability.ConversationEvents.CLARIFICATION_FAILED,
                        level=observability.EventLevel.ERROR,
                        data={
                            "request_id": request_id,
                            "error": result.error_message if result else "Unknown error",
                        },
                        description=f"Clarification failed for request {request_id}",
                    )

                    # Mark request as failed
                    await self.request_tracker.update_request(
                        request_id,
                        RequestStatus.FAILED,
                        error=f"Clarification failed: {result.error_message}",
                    )

                    # Failed requests stay in tracker; TTL cleanup handles purging.

                    # Remove from async requests set even on failure
                    self.observability_manager._async_requests.discard(request_id)
                    return False

            return False

        except Exception as e:
            observability.observe(
                event_type=observability.ConversationEvents.CLARIFICATION_FAILED,
                level=observability.EventLevel.ERROR,
                data={
                    "request_id": request_id,
                    "error_type": type(e).__name__,
                    "error": str(e),
                },
                description=f"Exception during clarification processing for request {request_id}",
            )

            # Mark request as failed on error
            try:

                await self.request_tracker.update_request(
                    request_id, RequestStatus.FAILED, error=f"Clarification processing error: {e}"
                )

                # Failed requests stay in tracker; TTL cleanup handles purging.

                # Remove from async requests set even on failure
                self.observability_manager._async_requests.discard(request_id)

            except Exception:
                pass  # Avoid nested exceptions

            return False

    def _get_builtin_mcp_prompts(self) -> str:
        """
        Get system prompt additions for enabled built-in MCP servers.

        Returns:
            Concatenated system prompts for all enabled built-in MCPs
        """
        # Get runtime configuration from configured services
        runtime_config = self.configured_services.get("runtime_config", {})
        builtin_mcps_config = runtime_config.get("built_in_mcps", True)

        # If built-in MCPs are disabled, return empty string
        if builtin_mcps_config is False:
            return ""

        # Get all available built-in MCPs
        try:
            available_mcps = list_builtin_mcps()

            # Determine which MCPs are enabled
            enabled_mcps = []

            if isinstance(builtin_mcps_config, bool) and builtin_mcps_config:
                # Simple mode - all enabled
                enabled_mcps = list(available_mcps.keys())
            elif isinstance(builtin_mcps_config, list):
                # Granular mode - only specified MCPs
                enabled_mcps = [
                    mcp_name for mcp_name in builtin_mcps_config if mcp_name in available_mcps
                ]

            # Load system prompts for enabled MCPs
            prompts = []

            for mcp_name in enabled_mcps:
                mcp_path = available_mcps[mcp_name]
                # Look for corresponding .md file
                prompt_path = mcp_path.with_suffix(".md")

                if prompt_path.exists():
                    try:
                        with open(prompt_path, "r", encoding="utf-8") as f:
                            prompt_content = f.read().strip()
                            if prompt_content:
                                prompts.append(prompt_content)
                    except Exception as e:
                        # Log warning about failed prompt loading
                        observability.observe(
                            event_type=observability.ErrorEvents.INTERNAL_ERROR,
                            level=observability.EventLevel.WARNING,
                            data={
                                "mcp_name": mcp_name,
                                "prompt_path": str(prompt_path),
                                "error": str(e),
                            },
                            description=f"Failed to load system prompt for built-in MCP '{mcp_name}': {e}",
                        )

            # Join all prompts with double newlines
            return "\n\n".join(prompts)

        except Exception as e:
            # Fail fast: If built-in MCPs are configured, they must work
            # InitEventFormatter will display the error clearly during init
            raise RuntimeError("Failed to initialize built-in MCP prompts") from e

    async def remember_user_info(
        self,
        user_id: str,
        properties: Union[dict, str],
    ) -> str:
        """Store user properties as contextual memory.

        Args:
            user_id: External user identifier
            properties: Dictionary of user properties to remember, or a string prompt

        Returns:
            A string response confirming the memory was saved
        """
        # Handle both dict and string inputs
        if isinstance(properties, dict):
            # Convert properties to first-person prompt with JSON
            try:
                # Use compact JSON format to minimize tokens
                # (fastjson produces compact output by default, no separators kwarg needed)
                json_str = json.dumps(properties, default=str)
            except (TypeError, ValueError) as e:
                # Fallback to string representation if JSON serialization fails
                observability.observe(
                    event_type=observability.ErrorEvents.SERIALIZATION_ERROR,
                    level=observability.EventLevel.WARNING,
                    data={"error": str(e), "properties_type": type(properties).__name__},
                    description="Failed to serialize properties to JSON, using string representation",
                )
                json_str = str(properties)

            prompt = (
                f"Here's my updated information: {json_str}. "
                "Please save this information in your memory. "
                "Once you're done storing this, reply only with 'Memories saved'."
            )
        else:
            # Use string directly as prompt, append instruction
            prompt = (
                f"{properties}. "
                "Please save this information in your memory. "
                "Once you're done storing this, reply only with 'Memories saved'."
            )

        # Use chat function with synchronous mode to ensure completion
        result = await self.chat(user_id=user_id, message=prompt, use_async=False)

        # Handle async generator to ensure non-streaming response
        if hasattr(result, "__aiter__"):
            # Collect all chunks from async generator
            chunks = []
            async for chunk in result:
                chunks.append(chunk)
            return "".join(chunks)

        return result

    # =========================================================================
    # WORKFLOW STATUS ENDPOINTS - Phase 2, Stream 2
    # =========================================================================

    def get_workflow_status(self, workflow_id: str) -> Optional[Workflow]:
        """
        Get the status of a specific workflow.

        Args:
            workflow_id: Unique workflow identifier

        Returns:
            Workflow object with current status or None if not found
        """
        return self.workflow_manager.get_workflow(workflow_id)

    def list_workflows(
        self,
        user_id: Optional[str] = None,
        status: Optional[WorkflowStatus] = None,
        limit: int = 100,
        offset: int = 0,
        include_active: bool = True,
        include_history: bool = True,
    ) -> List[Workflow]:
        """
        List workflows with optional filters.

        Args:
            user_id: Filter by user ID (requires user_id in workflow metadata)
            status: Filter by workflow status
            limit: Maximum number of workflows to return
            offset: Number of workflows to skip
            include_active: Include currently active workflows
            include_history: Include historical workflows

        Returns:
            List of workflows matching the filters
        """
        # Get workflows from workflow manager
        workflows = self.workflow_manager.get_workflows(
            include_active=include_active,
            include_history=include_history,
            include_pending=include_active,  # Include pending with active
            user_id=user_id,
            status=status,
            limit=limit + offset,  # Get extra for offset
        )

        # Apply pagination
        return workflows[offset : offset + limit]

    async def cancel_workflow(self, workflow_id: str) -> bool:
        """
        Cancel an active workflow.

        Args:
            workflow_id: Workflow to cancel

        Returns:
            True if workflow was cancelled, False if not found or already completed
        """
        # Use workflow manager to cancel the workflow
        success = self.workflow_manager.cancel_workflow(workflow_id)

        if success:
            # Notify workflow executor to stop execution
            await self.workflow_executor.cancel_workflow(workflow_id)

        return success

    def get_workflow_metrics(self) -> Dict[str, Any]:
        """
        Get aggregated workflow metrics.

        Returns:
            Dictionary containing workflow statistics
        """
        return self.workflow_manager.get_metrics()

    def get_active_workflow_ids(self) -> List[str]:
        """
        Get IDs of all currently active workflows.

        Returns:
            List of active workflow IDs
        """
        return self.workflow_manager.get_active_workflow_ids()

    def clear_workflow_history(self, older_than_days: int = 30) -> int:
        """
        Clear old workflows from history.

        Args:
            older_than_days: Clear workflows older than this many days

        Returns:
            Number of workflows cleared
        """
        return self.workflow_manager.clear_workflow_history(older_than_days)
