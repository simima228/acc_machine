class Cache:
    def __init__(self):
        self.lines = [None] * 4

    def lookup(self, addr):
        word_addr = addr // 4
        index = word_addr % len(self.lines)
        tag = word_addr // len(self.lines)

        line = self.lines[index]
        if line is None:
            return None

        stored_tag, value = line
        if stored_tag == tag:
            return value

        return None

    def fill(self, addr, value):
        word_addr = addr // 4
        index = word_addr % len(self.lines)
        tag = word_addr // len(self.lines)

        self.lines[index] = (tag, value)