"""Bounded room-instance question cache for immutable active quiz content."""
from collections import OrderedDict


class RoomQuestionCache:
    def __init__(self, capacity=32):
        self.capacity = capacity
        self._entries = OrderedDict()

    def get(self, room_pin, instance_id, quiz_id, load):
        # Never cache before the room instance has been initialized.
        if not instance_id:
            return load()
        key = (room_pin, instance_id, quiz_id)
        if key in self._entries:
            self._entries.move_to_end(key)
            return self._entries[key]
        questions = load()
        # Failed loads are never cached. Empty results are not retained.
        if questions:
            self._entries[key] = questions
            while len(self._entries) > self.capacity:
                self._entries.popitem(last=False)
        return questions

    def discard(self, room_pin, instance_id):
        for key in tuple(self._entries):
            if key[:2] == (room_pin, instance_id):
                self._entries.pop(key, None)
