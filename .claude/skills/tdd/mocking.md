# When to Mock

Mock at **system boundaries** only:

- External services (other systems over the network, message buses)
- Databases (sometimes - prefer a test DB or an in-memory one)
- Time/randomness
- File system (sometimes - prefer a temp directory such as pytest's `tmp_path`)
- Hardware and devices

Don't mock:

- Your own classes/modules
- Internal collaborators
- Anything you control

## Designing for Mockability

At system boundaries, design interfaces that are easy to mock:

**1. Use dependency injection**

Pass external dependencies in rather than creating them internally:

```python
# Easy to mock
def process_payment(order, payment_client):
    return payment_client.charge(order.total)

# Hard to mock
def process_payment(order):
    client = PaymentClient(os.environ["PAYMENT_KEY"])
    return client.charge(order.total)
```

```cpp
// Easy to mock: the boundary is an interface passed in
Receipt process_payment(const Order& order, PaymentClient& client) {
  return client.charge(order.total);
}

// Hard to mock: the dependency is built inside
Receipt process_payment(const Order& order) {
  RealPaymentClient client(std::getenv("PAYMENT_KEY"));
  return client.charge(order.total);
}
```

**2. Prefer specific interfaces over generic ones**

Create one method per external operation instead of one generic method with conditional logic:

```python
# GOOD: Each method is independently mockable
class UserStore(Protocol):
    def get_user(self, user_id: int) -> User: ...
    def get_orders(self, user_id: int) -> list[Order]: ...
    def create_order(self, data: NewOrder) -> Order: ...

# BAD: Mocking requires conditional logic inside the mock
class Store(Protocol):
    def request(self, operation: str, payload: dict) -> dict: ...
```

```cpp
// GOOD: Each method is independently mockable
class UserStore {
 public:
  virtual ~UserStore() = default;
  virtual User get_user(UserId id) = 0;
  virtual std::vector<Order> get_orders(UserId id) = 0;
  virtual Order create_order(const NewOrder& data) = 0;
};

// BAD: Mocking requires conditional logic inside the mock
class Store {
 public:
  virtual ~Store() = default;
  virtual Json request(std::string_view operation, const Json& payload) = 0;
};
```

The specific approach means:
- Each mock returns one specific shape
- No conditional logic in test setup
- Easier to see which operations a test exercises
- Type safety per operation
