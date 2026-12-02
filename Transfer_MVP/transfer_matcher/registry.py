from .models import ConfigError


class Registry:
    def __init__(self):
        self.rules, self.criteria = {}, {}

    def register_rule(self, name, function):
        if name in self.rules:
            raise ConfigError("Rule handler already registered: " + name)
        self.rules[name] = function

    def register_criterion(self, name, function):
        if name in self.criteria:
            raise ConfigError("Criterion handler already registered: " + name)
        self.criteria[name] = function
