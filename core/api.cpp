#include "api.hpp"

#include <cstdlib>
#include <fstream>
#include <sstream>
#include <stdexcept>

#include "process.hpp"

namespace fs = std::filesystem;
using nlohmann::json;

namespace gimble {

std::string clip(const std::string& s, size_t n) { return s.size() <= n ? s : s.substr(0, n) + "..."; }
std::string dump(const json& j) { return j.dump(-1, ' ', false, json::error_handler_t::replace); }
std::string env(const std::string& name) {
    const char* v = name.empty() ? nullptr : std::getenv(name.c_str());
    return v ? v : "";
}

// ---- settings ------------------------------------------------------------------------------------------------------

struct Format { const char *path, *key_header; };
static const std::map<std::string, Format> FORMATS = {
    {"chat", {"/chat/completions", "Authorization: Bearer {key}"}},
    {"responses", {"/responses", "Authorization: Bearer {key}"}},
    {"anthropic", {"/messages", "x-api-key: {key}"}},
};

static bool local(const std::string& url) {
    for (std::string start : {"http://127.0.0.1", "http://localhost", "http://[::1]"}) {
        if (url.rfind(start, 0)) continue;
        char next = url.size() > start.size() ? url[start.size()] : '/';
        if ((next == '/' || next == ':') && url.find('@') == std::string::npos) return true;
    }
    return false;
}

Model read_model(const json& config, const std::string& mode) {
    if (!config.contains(mode)) throw std::runtime_error("gimble.toml has no [" + mode + "] section");
    const json& c = config[mode];
    auto text = [&](const char* name, const std::string& otherwise = "") { return c.value(name, otherwise); };
    Model m;
    m.mode = mode;
    m.api = text("api", "chat");
    auto format = FORMATS.find(m.api);
    if (format == FORMATS.end()) throw std::runtime_error("[" + mode + "] api is \"" + m.api + "\"; it can be chat, responses or anthropic");
    m.model = text("model");
    m.url = text("url");                                     // a full address, for providers with their own paths
    if (m.url.empty()) {
        m.url = text("base_url");
        while (!m.url.empty() && m.url.back() == '/') m.url.pop_back();
        if (!m.url.empty()) m.url += format->second.path;
    }
    if (m.url.empty() || m.model.empty()) throw std::runtime_error("[" + mode + "] needs model, and base_url or url");
    m.key = env(text("api_key_env"));
    m.key_header = text("key_header", format->second.key_header);
    if (c.contains("api_key_env") && m.key.empty())
        throw std::runtime_error(mode + " mode needs an API key in the environment variable " + text("api_key_env"));
    if (!m.key.empty() && m.key_header.find("{key}") == std::string::npos)
        throw std::runtime_error("[" + mode + "] key_header must say where the key goes, such as \"api-key: {key}\"");
    if (!m.key.empty() && m.url.rfind("https://", 0) && !local(m.url))
        throw std::runtime_error("[" + mode + "] would send your key unencrypted to " + m.url + "; use https");
    if (m.api == "anthropic") m.headers["anthropic-version"] = "2026-10-21";
    if (c.contains("headers")) for (const auto& [name, value] : c["headers"].items()) m.headers[name] = value.get<std::string>();
    m.extra = c.value("extra", json::object());
    m.context_chars = c.value("context_chars", mode == "light" ? 48000 : 0);
    if (m.context_chars && m.api != "chat") {
        // These providers sign a turn together with everything before it, so an edited history is refused.
        if (c.contains("context_chars")) throw std::runtime_error("[" + mode + "] context_chars only works with api = \"chat\"");
        m.context_chars = 0;
    }
    return m;
}

// ---- requests ------------------------------------------------------------------------------------------------------

static json arguments_of(const std::string& raw) {
    json a = json::parse(raw.empty() ? "{}" : raw, nullptr, false);
    return a.is_object() ? a : json::object();
}

static json chat_body(const std::string& system, const std::vector<Turn>& talk, const json& tools) {
    json messages = json::array({{{"role", "system"}, {"content", system}}});
    for (const auto& t : talk) {
        if (t.who == Turn::person) messages.push_back({{"role", "user"}, {"content", t.text}});
        else if (t.who == Turn::tool) messages.push_back({{"role", "tool"}, {"tool_call_id", t.id}, {"content", t.text}});
        else messages.push_back(t.raw);
    }
    json list = json::array();
    for (const auto& t : tools) list.push_back({{"type", "function"}, {"function", t}});
    return {{"messages", messages}, {"tools", list}};
}

static json responses_body(const std::string& system, const std::vector<Turn>& talk, const json& tools) {
    json input = json::array();
    for (const auto& t : talk) {
        if (t.who == Turn::person) input.push_back({{"role", "user"}, {"content", t.text}});
        else if (t.who == Turn::tool) input.push_back({{"type", "function_call_output"}, {"call_id", t.id}, {"output", t.text}});
        else for (const auto& item : t.raw) input.push_back(item);
    }
    json list = json::array();
    for (json t : tools) { t["type"] = "function"; t["strict"] = false; list.push_back(t); }
    // Nothing is kept on the provider's side, so its reasoning comes back encrypted and is sent again.
    return {{"instructions", system}, {"input", input}, {"tools", list}, {"store", false},
            {"include", {"reasoning.encrypted_content"}}};
}

static json anthropic_body(const std::string& system, const std::vector<Turn>& talk, const json& tools) {
    json messages = json::array();
    for (const auto& t : talk) {
        if (t.who == Turn::model) { messages.push_back({{"role", "assistant"}, {"content", t.raw}}); continue; }
        json block = t.who == Turn::person ? json{{"type", "text"}, {"text", t.text}}
                                           : json{{"type", "tool_result"}, {"tool_use_id", t.id}, {"content", t.text}};
        // All results of one turn belong in one message.
        if (!messages.empty() && messages.back()["role"] == "user") messages.back()["content"].push_back(block);
        else messages.push_back({{"role", "user"}, {"content", json::array({block})}});
    }
    json list = json::array();
    for (const auto& t : tools) list.push_back({{"name", t["name"]}, {"description", t["description"]}, {"input_schema", t["parameters"]}});
    return {{"system", system}, {"messages", messages}, {"tools", list}, {"max_tokens", 16000},
            {"cache_control", {{"type", "ephemeral"}}}};      // each step resends the talk so far; cached, that costs far less
}

json make_body(const Model& m, const std::string& system, const std::vector<Turn>& talk, const json& tools) {
    json body = m.api == "anthropic" ? anthropic_body(system, talk, tools)
              : m.api == "responses" ? responses_body(system, talk, tools) : chat_body(system, talk, tools);
    body["model"] = m.model;
    body.update(m.extra);
    return body;
}

// ---- answers -------------------------------------------------------------------------------------------------------

static std::string str(const json& j, const char* key) {
    return j.is_object() && j.contains(key) && j[key].is_string() ? j[key].get<std::string>() : "";
}

static long number(const json& j, const char* group, const char* key) {
    return j.contains(group) && j[group].is_object() && j[group].contains(key) && j[group][key].is_number() ? j[group][key].get<long>() : 0;
}

static Turn chat_turn(const json& r) {
    Turn t{Turn::model};
    const json& choice = r.at("choices").at(0);
    t.raw = choice.at("message");
    for (auto f = t.raw.begin(); f != t.raw.end();)          // empty extras, such as "audio": null, are not always taken back
        f = f->is_null() || (f->is_array() && f->empty()) ? t.raw.erase(f) : std::next(f);
    if (!t.raw.contains("role")) t.raw["role"] = "assistant";
    if (!t.raw.contains("content")) t.raw["content"] = "";
    if (t.raw["content"].is_string()) t.text = t.raw["content"];
    else if (t.raw["content"].is_array()) for (const auto& part : t.raw["content"]) t.text += str(part, "text");
    if (t.raw.contains("tool_calls") && t.raw["tool_calls"].is_array())
        for (auto& c : t.raw["tool_calls"]) {
            json& a = c["function"]["arguments"];
            if (!a.is_string()) a = a.is_null() ? "{}" : dump(a);
            t.calls.push_back({str(c, "id"), str(c["function"], "name"), a});
            // Servers refuse a conversation that holds broken JSON, so a call cut off half-way goes back without it.
            if (!json::parse(a.get<std::string>(), nullptr, false).is_object()) a = "{}";
        }
    std::string why = str(choice, "finish_reason");
    t.cut = why == "length";
    if (why == "content_filter") t.refused = "the provider's content filter stopped it";
    else if (t.calls.empty()) t.refused = str(t.raw, "refusal");
    t.tokens_in = number(r, "usage", "prompt_tokens");
    t.tokens_out = number(r, "usage", "completion_tokens");
    return t;
}

static Turn responses_turn(const json& r) {
    Turn t{Turn::model};
    t.raw = r.at("output");
    for (auto& item : t.raw) {
        if (str(item, "type") == "function_call") {
            t.calls.push_back({str(item, "call_id"), str(item, "name"), str(item, "arguments")});
            if (!json::parse(str(item, "arguments"), nullptr, false).is_object()) item["arguments"] = "{}";
        }
        if (str(item, "type") == "message" && item.contains("content"))
            for (const auto& part : item["content"]) {
                t.text += str(part, "text");
                if (str(part, "type") == "refusal") t.refused = str(part, "refusal");
            }
    }
    std::string why = r.contains("incomplete_details") ? str(r["incomplete_details"], "reason") : "";
    t.cut = why == "max_output_tokens";
    if (why == "content_filter") t.refused = "the provider's content filter stopped it";
    if (str(r, "status") == "failed") throw std::runtime_error(r.contains("error") ? str(r["error"], "message") : "the response failed");
    t.tokens_in = number(r, "usage", "input_tokens");
    t.tokens_out = number(r, "usage", "output_tokens");
    return t;
}

static Turn anthropic_turn(const json& r) {
    Turn t{Turn::model};
    t.raw = r.at("content");
    for (const auto& block : t.raw) {
        if (str(block, "type") == "text") t.text += str(block, "text");
        if (str(block, "type") == "tool_use") t.calls.push_back({str(block, "id"), str(block, "name"), dump(block.at("input"))});
    }
    std::string why = str(r, "stop_reason");
    if (why == "refusal") {
        std::string more = r.contains("stop_details") ? str(r["stop_details"], "explanation") : "";
        t.refused = more.empty() ? "the model declined this request" : more;
    } else {
        t.cut = !t.calls.empty() && why != "tool_use";       // only a turn that ended for its tools has whole calls
    }
    t.tokens_in = number(r, "usage", "input_tokens") + number(r, "usage", "cache_read_input_tokens")
                + number(r, "usage", "cache_creation_input_tokens");
    t.tokens_out = number(r, "usage", "output_tokens");
    return t;
}

Turn read_turn(const Model& m, const json& r) {
    try {
        return m.api == "anthropic" ? anthropic_turn(r) : m.api == "responses" ? responses_turn(r) : chat_turn(r);
    } catch (const json::exception&) {
        throw std::runtime_error("the " + m.mode + " model's answer is not in the \"" + m.api + "\" format: " + clip(dump(r), 300));
    }
}

// ---- network -------------------------------------------------------------------------------------------------------

// curl's config syntax. Line breaks are dropped so that no value can add a setting.
static std::string curl_quote(const std::string& s) {
    std::string out = "\"";
    for (char c : s) { if (c == '"' || c == '\\') out += '\\'; if (c != '\n' && c != '\r') out += c; }
    return out + "\"";
}

static std::string message_in(const std::string& text) {
    json j = json::parse(text, nullptr, false);
    if (j.is_array() && !j.empty()) j = j[0];                // Gemini wraps its errors in a list
    if (j.is_object() && j.contains("error")) {
        if (j["error"].is_string()) return j["error"];
        if (!str(j["error"], "message").empty()) return str(j["error"], "message");
    }
    return text;
}

// The system's curl does the web request, so https works everywhere. Keys go in over a pipe, never as an argument.
Turn chat(const Model& m, const std::string& system, const std::vector<Turn>& talk, const json& tools, const fs::path& scratch, long seconds) {
    if (seconds < 1) throw std::runtime_error("out of time");
    fs::path request = scratch / "request.json", response = scratch / "response.json";
    { std::ofstream(request) << dump(make_body(m, system, talk, tools)); }
    fs::permissions(request, fs::perms::owner_read | fs::perms::owner_write);
    std::string limit = std::to_string(seconds);
    // curl itself waits and tries again on 408, 429 and 5xx, and heeds Retry-After.
    Process curl({"curl", "-sS", "--retry", "3", "--retry-max-time", limit, "--max-time", limit, "-w", "%{http_code}", "-K", "-"}, true);
    std::string settings = "url = " + curl_quote(m.url) + "\nheader = \"Content-Type: application/json\"\ndata-binary = "
                         + curl_quote("@" + request.string()) + "\noutput = " + curl_quote(response.string()) + "\n";
    for (const auto& [name, value] : m.headers) settings += "header = " + curl_quote(name + ": " + value) + "\n";
    if (!m.key.empty()) {
        std::string header = m.key_header;
        header.replace(header.find("{key}"), 5, m.key);
        settings += "header = " + curl_quote(header) + "\n";
    }
    curl.send(settings);
    auto [printed, code] = curl.finish();
    std::stringstream body;
    body << std::ifstream(response).rdbuf();
    std::error_code ignore;
    fs::remove(request, ignore);
    fs::remove(response, ignore);
    if (code) throw std::runtime_error("cannot reach the " + m.mode + " model at " + m.url + ": " + clip(printed, 300));
    std::string status = printed.size() >= 3 ? printed.substr(printed.size() - 3) : printed;
    if (status[0] != '2') throw std::runtime_error("the " + m.mode + " model's server answered " + status + ": " + clip(message_in(body.str()), 400));
    json got = json::parse(body.str(), nullptr, false);
    if (!got.is_object()) throw std::runtime_error("the " + m.mode + " model's server did not answer with JSON: " + clip(body.str(), 200));
    return read_turn(m, got);
}

void trim(const Model& m, std::vector<Turn>& talk) {
    if (!m.context_chars) return;
    size_t size = 0;
    for (const auto& t : talk) size += t.who == Turn::model ? dump(t.raw).size() : t.text.size();
    for (size_t i = 1; size > m.context_chars && i + 8 < talk.size(); ++i) {
        if (talk[i].who != Turn::tool || talk[i].text.size() < 500) continue;
        size -= talk[i].text.size() - 300;
        talk[i].text = talk[i].text.substr(0, 250) + "\n(older result shortened; ask again if you need it)";
    }
}

}  // namespace gimble
