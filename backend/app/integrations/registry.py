"""Catalogue of supported providers. Adding a provider = adding a descriptor + adapter here."""

from app.integrations.base import Capability, ConfigField, ProviderDescriptor
from app.integrations.providers import crm, google, health

API_KEY = ConfigField("api_key", "API key", secret=True)
PRICE_FIELDS = (
    ConfigField("input_price_per_mtok", "Input price (USD per 1M tokens)", required=False,
                help="Optional. Used only to estimate spend in the usage log."),
    ConfigField("output_price_per_mtok", "Output price (USD per 1M tokens)", required=False,
                help="Optional. Used only to estimate spend in the usage log."),
)

PROVIDERS: dict[str, ProviderDescriptor] = {
    d.key: d
    for d in [
        ProviderDescriptor(
            key="openai",
            name="OpenAI-compatible LLM",
            capabilities=(Capability.llm,),
            description="Language model for evidence extraction and scoring rationale. Works with OpenAI or any "
                        "OpenAI-compatible API (Gemini, Groq, OpenRouter, Ollama) via the base URL.",
            fields=(
                API_KEY,
                ConfigField("model", "Model", required=False, placeholder="gpt-5.4-mini",
                            help="Must support JSON-schema structured output. Leave empty for gpt-5.4-mini."),
                ConfigField("base_url", "Base URL", required=False, placeholder="https://api.openai.com/v1",
                            help="Leave empty for OpenAI. Gemini: https://generativelanguage.googleapis.com/v1beta/openai/"),
                *PRICE_FIELDS,
            ),
            docs_url="https://platform.openai.com/docs/guides/structured-outputs",
            cost_note="Billed per token by the provider you point it at; OpenAI requires prepaid credits. "
                      "Some providers offer free tiers with rate limits and different data-use terms.",
            licence="Commercial API",
            health_check_note="Retrieves the configured model from the Models endpoint (no tokens consumed).",
            health_check=health.check_openai,
            default_priority=10,
        ),
        ProviderDescriptor(
            key="anthropic",
            name="Anthropic Claude",
            capabilities=(Capability.llm,),
            description="Primary reasoning model for extraction, scoring rationale, drafting and reply classification.",
            fields=(
                API_KEY,
                ConfigField("model", "Default model", required=False, placeholder="claude-opus-5-5",
                            help="Leave empty to use claude-opus-5-5."),
                *PRICE_FIELDS,
            ),
            docs_url="https://platform.claude.com/docs",
            cost_note="Billed per token by Anthropic. API billing is separate from Claude.ai subscriptions.",
            licence="Commercial API",
            health_check_note="Retrieves the configured model from the Models API (no tokens consumed).",
            health_check=health.check_anthropic,
            default_priority=20,
        ),
        ProviderDescriptor(
            key="tavily",
            name="Tavily",
            capabilities=(Capability.web_search,),
            description="Web search tuned for AI agents. Used first for news, funding and compliance mentions when configured.",
            fields=(API_KEY,),
            docs_url="https://docs.tavily.com",
            cost_note="Free plan: 1,000 credits/month. Pay-as-you-go about $0.008/credit (checked Dec 2026).",
            licence="Commercial API",
            health_check_note="Runs one basic search — consumes 1 credit.",
            health_check=health.check_tavily,
            default_priority=10,
        ),
        ProviderDescriptor(
            key="searxng",
            name="SearXNG",
            capabilities=(Capability.web_search,),
            description="Self-hosted metasearch. Fallback (or default) search provider with no per-query cost.",
            fields=(ConfigField("base_url", "Instance URL", placeholder="http://localhost:8888",
                                help="Your own instance with the JSON format enabled."),),
            docs_url="https://docs.searxng.org",
            cost_note="Free and self-hosted (AGPL-3.0).",
            licence="AGPL-3.0",
            health_check_note="Runs one JSON search against your instance.",
            health_check=health.check_searxng,
            default_priority=20,
        ),
        ProviderDescriptor(
            key="hunter",
            name="Hunter",
            capabilities=(Capability.email_discovery, Capability.email_verification),
            description="Optional email finder and verifier.",
            fields=(API_KEY,),
            docs_url="https://hunter.io/api-documentation/v2",
            cost_note="Free plan: 50 credits/month shared between searches and verifications (checked Dec 2026).",
            licence="Commercial API",
            health_check_note="Calls the account endpoint (does not consume credits).",
            health_check=health.check_hunter,
            default_priority=20,
        ),
        ProviderDescriptor(
            key="apollo",
            name="Apollo",
            capabilities=(Capability.company_enrichment, Capability.person_discovery, Capability.email_discovery),
            description="Optional people and company data. Endpoint availability depends on your Apollo plan.",
            fields=(API_KEY,),
            docs_url="https://docs.apollo.io",
            cost_note="Plan-dependent credits; free-plan endpoint access varies.",
            licence="Commercial API",
            health_check_note="Calls the auth health endpoint.",
            health_check=health.check_apollo,
            default_priority=30,
        ),
        ProviderDescriptor(
            key="openenrich",
            name="OpenEnrich (self-hosted)",
            capabilities=(Capability.email_discovery, Capability.email_verification),
            description="Local-first email finder/verifier. Adapter pending confirmation of the exact project and API.",
            fields=(ConfigField("base_url", "Instance URL"),),
            docs_url="https://github.com/openenrich",
            cost_note="Free engine (AGPL-3.0); optional paid provider keys.",
            licence="AGPL-3.0",
            health_check_note="Not available yet.",
            available_from_milestone=3,
            default_priority=10,
        ),
        ProviderDescriptor(
            key="google",
            name="Google (Gmail + Calendar)",
            capabilities=(Capability.mail, Capability.calendar),
            description="Sends approved emails from your mailbox, reads replies and bounces, finds free slots and "
                        "books calls. One OAuth consent; the refresh token is stored encrypted.",
            fields=(
                ConfigField("client_id", "OAuth client ID",
                            help="Google Cloud console → APIs & Services → Credentials → OAuth client (Web). "
                                 "Enable the Gmail and Calendar APIs."),
                ConfigField("client_secret", "OAuth client secret", secret=True,
                            help="Add the redirect URI shown below to the client's authorised redirect URIs."),
            ),
            docs_url="https://developers.google.com/gmail/api/guides",
            cost_note="Free within Google API quotas. Gmail sending limits apply (about 2,000/day on Workspace, "
                      "500/day on personal accounts); this app's own daily limit is lower.",
            licence="Google API",
            health_check_note="Refreshes the access token and reads the mailbox profile (no email is sent).",
            health_check=google.check_google,
            oauth=True,
            default_priority=10,
        ),
        ProviderDescriptor(
            key="twenty",
            name="Twenty CRM",
            capabilities=(Capability.crm,),
            description="Pipeline changes (contacted, replied, meeting booked, opted out) are written to an outbox "
                        "and delivered to Twenty: company, person, one opportunity per company and a note per event.",
            fields=(
                ConfigField("base_url", "Instance URL", placeholder="https://crm.example.com",
                            help="Your Twenty instance (self-hosted or Twenty Cloud), without /rest."),
                API_KEY,
                ConfigField("stage_map", "Opportunity stages (JSON)", required=False,
                            placeholder='{"contacted": "NEW", "replied": "SCREENING", "meeting_booked": "MEETING"}',
                            help="Only if your opportunity stages differ from Twenty's defaults."),
            ),
            docs_url="https://twenty.com/developers",
            cost_note="Free self-hosted (AGPL-3.0) or Twenty Cloud.",
            licence="AGPL-3.0",
            health_check_note="Reads one page of companies (nothing is written).",
            health_check=crm.check_twenty,
            default_priority=10,
        ),
    ]
}


def get_provider(key: str) -> ProviderDescriptor | None:
    return PROVIDERS.get(key)
