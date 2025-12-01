class Memory:
    def __init__(self, max_items=500):
        self.actions = []
        self.max_items = max_items

    def push(self, action_record):
        self.actions.append(action_record)
        if len(self.actions) > self.max_items:
            self.actions = self.actions[-self.max_items:]

    def last(self, n=10):
        return self.actions[-n:]
