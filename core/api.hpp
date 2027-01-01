// Talks to a model through any provider. The rest of Gimble sees one kind of conversation; the three request formats in
// use live here:
//   chat       OpenAI's Chat Completions, which most providers and local servers also speak
//   responses  OpenAI's Responses, which its newest models need for tools
//   anthropic  Anthropic's Messages
#pragma once
#include <filesystem>
#include <map>
#include <string>
#include <vector>

#include "vendor/json.hpp"

namespace gimble {

struct Model {
    std::string mode, api, url, model, key, key_header;
    std::map<std::string, std::string> headers;
    nlohmann::json extra = nlohmann::json::object();
    size_t context_chars = 0;            // shorten older tool results beyond this; 0 never does
};

struct Call { std::string id, name, arguments; };

struct Turn {
    enum Who { person, model, tool } who;
    std::string text, id;                // id says which call a tool's result answers
    std::vector<Call> calls;             // what the model asked for
    nlohmann::json raw;                  // the model's turn as the provider sent it. Some providers sign their turns,
                                         // so it goes back exactly as it came.
    bool cut = false;                    // the model hit its length limit: its calls may be incomplete
    std::string refused;                 // why the provider or model declined, if it did
    long tokens_in = 0, tokens_out = 0;
};

// Reads one mode's section of gimble.toml. Throws with what to fix.
Model read_model(const nlohmann::json& config, const std::string& mode);

// The request body, and the turn a response holds. Kept apart from the network so they can be tested alone.
nlohmann::json make_body(const Model& m, const std::string& system, const std::vector<Turn>& talk, const nlohmann::json& tools);
Turn read_turn(const Model& m, const nlohmann::json& response);

// Sends the conversation and returns the model's turn. `scratch` is a private folder for the request.
Turn chat(const Model& m, const std::string& system, const std::vector<Turn>& talk, const nlohmann::json& tools,
          const std::filesystem::path& scratch, long seconds);

// Shortens the oldest tool results when the talk is longer than m.context_chars. The newest four stay whole.
void trim(const Model& m, std::vector<Turn>& talk);

std::string clip(const std::string& s, size_t n);
std::string env(const std::string& name);
std::string dump(const nlohmann::json& j);

}  // namespace gimble
