class AnyType(str):
    def __ne__(self, other):
        return False


ANY = AnyType("*")
