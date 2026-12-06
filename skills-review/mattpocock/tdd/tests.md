# Good and Bad Tests

Examples are in Python (pytest) and C++ (GoogleTest). Use whatever framework the repo already uses.

## Good Tests

**Integration-style**: Test through real interfaces, not mocks of internal parts.

```python
# GOOD: Tests observable behavior
def test_user_can_checkout_with_valid_cart():
    cart = Cart()
    cart.add(product)
    result = checkout(cart, payment_method)
    assert result.status == "confirmed"
```

```cpp
// GOOD: Tests observable behavior
TEST(Checkout, UserCanCheckoutWithValidCart) {
  Cart cart;
  cart.add(product);
  const auto result = checkout(cart, payment_method);
  EXPECT_EQ(result.status, Status::Confirmed);
}
```

Characteristics:

- Tests behavior users/callers care about
- Uses public API only
- Survives internal refactors
- Describes WHAT, not HOW
- One logical assertion per test

## Bad Tests

**Implementation-detail tests**: Coupled to internal structure.

```python
# BAD: Tests implementation details
def test_checkout_calls_payment_service_process(mocker):
    process = mocker.patch("shop.checkout.payment_service.process")
    checkout(cart, payment)
    process.assert_called_once_with(cart.total)
```

```cpp
// BAD: Tests implementation details
TEST(Checkout, CallsPaymentServiceProcess) {
  MockPaymentService payments;
  EXPECT_CALL(payments, process(cart.total())).Times(1);
  checkout(cart, payments);
}
```

Red flags:

- Mocking internal collaborators
- Testing private methods (or `#define private public`, friend test classes)
- Asserting on call counts/order
- Test breaks when refactoring without behavior change
- Test name describes HOW not WHAT
- Verifying through external means instead of interface

```python
# BAD: Bypasses interface to verify
def test_create_user_saves_to_database(db):
    create_user(name="Alice")
    row = db.execute("SELECT * FROM users WHERE name = ?", ("Alice",)).fetchone()
    assert row is not None

# GOOD: Verifies through interface
def test_created_user_is_retrievable():
    user = create_user(name="Alice")
    assert get_user(user.id).name == "Alice"
```

```cpp
// GOOD: Verifies through interface
TEST(Users, CreatedUserIsRetrievable) {
  const auto user = create_user({.name = "Alice"});
  EXPECT_EQ(get_user(user.id).name, "Alice");
}
```

**Tautological tests**: Expected value restates the implementation, so the test passes by construction.

```python
# BAD: Expected value is recomputed the way the code computes it
def test_calculate_total_sums_line_items():
    items = [Item(price=10), Item(price=5)]
    expected = sum(i.price for i in items)
    assert calculate_total(items) == expected

# GOOD: Expected value is an independent, known literal
def test_calculate_total_sums_line_items():
    assert calculate_total([Item(price=10), Item(price=5)]) == 15
```

```cpp
// BAD: Expected value is recomputed the way the code computes it
TEST(Total, SumsLineItems) {
  const std::vector<Item> items{{.price = 10}, {.price = 5}};
  const int expected = std::accumulate(items.begin(), items.end(), 0,
      [](int sum, const Item& i) { return sum + i.price; });
  EXPECT_EQ(calculate_total(items), expected);
}

// GOOD: Expected value is an independent, known literal
TEST(Total, SumsLineItems) {
  EXPECT_EQ(calculate_total({{.price = 10}, {.price = 5}}), 15);
}
```
