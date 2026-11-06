# Menus of the consult brains

A host's menu export is business data: it never goes into an image. Keep the files here (`*.json` is gitignored) and
point a consult brain at one in `terraform.tfvars`, with a path relative to `infra/terraform/root`:

```hcl
brains = {
  nano = { priority = 20, kind = "consult", menu = "../../../deploy/menus/menu-restaurant-1.neurons.json" }
}
```

`terraform apply` uploads it to the private menus bucket (`infra/terraform/root/menus.tf`); the brain's task copies
it onto its volume when it starts. Changing the file and applying again uploads the new version and restarts the
brain; no new image is needed.

ai-waiter-pro's restaurant `1`, for example:

```bash
cp ../ai-waiter-pro/docs/neurons/menu-restaurant-1.neurons.json deploy/menus/
```
