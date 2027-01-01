// Decides whether an action goes ahead. This is code, not a prompt: nothing the model or a file says can change it.
#pragma once
#include <filesystem>
#include <string>
#include <vector>

#include "vendor/json.hpp"

namespace gimble {

enum class Risk { look, undoable, costly };

struct Verdict {
    Risk risk;
    std::string action, target;     // what the person is asked about, in plain words
};

// Lower-cases and splits on everything but letters and digits, so "--Force", "isolate_host" and "rm -rf" give words.
std::vector<std::string> words(const std::string& text);

// `job` is the folder the person gave Gimble to work in and `harness` the harness's source. Everything else on the
// computer is the person's own: reading it may send it to an API, so that needs their OK too. In paths, HARNESS/ stands
// for the harness's source. An action this cannot place is costly.
Verdict judge(const std::string& tool, const nlohmann::json& args, const std::filesystem::path& job,
              const std::filesystem::path& harness);

}  // namespace gimble
