import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlsplit

from django.conf import settings
from django.utils.text import slugify
from django.core.cache import cache
import requests

logger = logging.getLogger(__name__)

CACHE_KEY_SNAPSHOT = 'inventory:catalogue:v2'
CACHE_KEY_BRANCHES = 'inventory:branches:v2'
CACHE_TTL = 60  # seconds
PARTIAL_CACHE_TTL = 5  # retry unconfirmed branches sooner
LAST_KNOWN_CATALOGUE_TTL = 60 * 60


def _slugify_branch_name(name):
    return name.lower().replace(' ', '-')


def _build_branch_stock(product, branch_id, branch_name, quantity):
    return {
        'branch_id': branch_id,
        'branch_name': branch_name,
        'quantity': quantity,
        'in_stock': quantity > 0,
    }


def _serialize_product(product, stock_entries):
    return {
        'prod_code': product.prod_code,
        'prod_name': product.prod_name,
        'category_name': product.product_line.name if product.product_line else None,
        'description': product.description or None,
        'image_url': product.image_url or None,
        'image': product.image.url if product.image else None,
        'stock': stock_entries,
    }


def get_local_branch_info():
    """Return this instance's branch info from settings."""
    name = getattr(settings, 'BRANCH_NAME', 'Main Shop')
    return {
        'id': getattr(settings, 'BRANCH_ID', '') or _slugify_branch_name(name),
        'name': name,
    }


def get_local_products():
    """Return products with stock for this local branch."""
    from payments.models import Product, ProductLine

    branch = get_local_branch_info()
    excluded_lines = ProductLine.objects.filter(name__iexact='registration')
    excluded_line_ids = list(excluded_lines.values_list('id', flat=True))

    products = Product.objects.filter(
        is_active=True,
    ).exclude(
        product_line_id__in=excluded_line_ids,
    ).exclude(
        product_line__isnull=True,
    ).select_related('product_line')

    result = []
    for product in products:
        stock_entry = _build_branch_stock(
            product, branch['id'], branch['name'], product.quantity
        )
        result.append(_serialize_product(product, [stock_entry]))
    return result


def get_local_product_by_code(code):
    """Return a single product with stock for this local branch."""
    from payments.models import Product, ProductLine

    branch = get_local_branch_info()
    excluded_lines = ProductLine.objects.filter(name__iexact='registration')
    excluded_line_ids = list(excluded_lines.values_list('id', flat=True))

    try:
        product = Product.objects.filter(
            prod_code=code,
            is_active=True,
        ).exclude(
            product_line_id__in=excluded_line_ids,
        ).exclude(
            product_line__isnull=True,
        ).select_related('product_line').get()
    except Product.DoesNotExist:
        return None

    stock_entry = _build_branch_stock(
        product, branch['id'], branch['name'], product.quantity
    )
    return _serialize_product(product, [stock_entry])


def _normalize_remote_product(product, branch):
    """Convert remote serializer fields to local internal format."""
    return {
        'prod_code': product['code'],
        'prod_name': product['name'],
        'category_name': product.get('category'),
        'description': product.get('description'),
        'image_url': product.get('imageUrl'),
        'image': None,
        'stock': [
            {
                'branch_id': branch['id'],
                'branch_name': branch['name'],
                'quantity': s['quantity'],
                'in_stock': s['inStock'],
            }
            for s in product.get('stock', [])
        ],
    }


def _fetch_branch_products(target_url, branch, api_key, timeout=5):
    """Return a branch's products or None when its stock cannot be confirmed."""
    try:
        url = target_url.rstrip('/') + '/api/v1/inventory/branch-products/'
        response = requests.get(
            url,
            headers={'Authorization': f'Bearer {api_key}'},
            timeout=timeout,
        )
        response.raise_for_status()
        products = response.json()['products']
        if not isinstance(products, list):
            raise ValueError("Expected a product list")
        return [_normalize_remote_product(product, branch) for product in products]
    except (requests.RequestException, KeyError, TypeError, ValueError):
        logger.warning("Unable to confirm catalogue stock for branch %s", branch['id'])
        return None


def _merge_products(local_products, remote_products_list):
    """Merge products from multiple branches by product code."""
    merged = {}
    for product in local_products:
        merged[product['prod_code']] = product

    for remote_list in remote_products_list:
        for product in remote_list:
            code = product['prod_code']
            if code in merged:
                merged[code]['stock'].extend(product['stock'])
            else:
                merged[code] = product

    return list(merged.values())


def _get_target_branches():
    """Return list of target branch configs from settings."""
    return getattr(settings, 'PAYMENT_RELAY_TARGETS', [])


def _target_branch_info(target):
    return {
        'id': target.get('id') or _slugify_branch_name(target['name']),
        'name': target['name'],
    }


def get_bi_branch_directory():
    """Use the same deployment registry as the cross-branch inventory API."""
    local = get_local_branch_info()["name"]
    remote = []
    for target in _get_target_branches():
        url = urlsplit(target["url"])
        if (
            url.scheme not in {"http", "https"} or not url.hostname
            or url.username or url.password or url.query or url.fragment
        ):
            raise ValueError("Invalid branch API address")
        remote.append({
            "id": slugify(target["name"]),
            "name": target["name"],
            "base_url": url.geturl().rstrip("/") + "/api/v1/",
        })
    return {
        "local": {"id": slugify(local), "name": local},
        "remote": remote,
    }


def get_inventory_snapshot(use_cache=True):
    """Return confirmed inventory products and catalogue availability by branch."""
    if use_cache:
        cached = cache.get(CACHE_KEY_SNAPSHOT)
        if cached is not None:
            return cached

    api_key = getattr(settings, 'VITE_INVENTORY_API_KEY', '')
    local = get_local_products()
    targets = _get_target_branches()
    remote_results = []
    unconfirmed_branches = []
    last_known_products = {}

    with ThreadPoolExecutor(max_workers=10) as executor:
        futures = {}
        for target in targets:
            branch = _target_branch_info(target)
            if api_key:
                future = executor.submit(_fetch_branch_products, target['url'], branch, api_key)
                futures[future] = branch
            else:
                unconfirmed_branches.append(branch)

        for future in as_completed(futures):
            branch = futures[future]
            confirmed_products = future.result()
            key = f"inventory:last-known-catalogue:{branch['id']}"
            if confirmed_products is None:
                unconfirmed_branches.append(branch)
                for product in cache.get(key, []):
                    last_known_products.setdefault(product['prod_code'], product)
                continue

            remote_results.append(confirmed_products)
            cache.set(key, [{**product, 'stock': []} for product in confirmed_products], LAST_KNOWN_CATALOGUE_TTL)

    products = _merge_products(local, remote_results)
    confirmed_codes = {product['prod_code'] for product in products}
    snapshot = {
        'products': products,
        'catalogue_products': products + [
            product for code, product in last_known_products.items() if code not in confirmed_codes
        ],
        'unconfirmed_branches': unconfirmed_branches,
    }
    if use_cache:
        ttl = PARTIAL_CACHE_TTL if unconfirmed_branches else CACHE_TTL
        cache.set(CACHE_KEY_SNAPSHOT, snapshot, ttl)
    return snapshot


def get_aggregated_products(use_cache=True):
    return get_inventory_snapshot(use_cache=use_cache)['products']


def get_aggregated_product_by_code(code, use_cache=True):
    """Fetch a single product aggregated across all branches."""
    products = get_aggregated_products(use_cache=use_cache)
    for product in products:
        if product['prod_code'] == code:
            return product
    return None


def filter_products_by_category(products, category_name):
    """Filter products by category name."""
    return [
        p for p in products
        if p.get('category_name') and p['category_name'].lower() == category_name.lower()
    ]


def get_branches(use_cache=True):
    """Return list of all known branches (self + targets)."""
    if use_cache:
        cached = cache.get(CACHE_KEY_BRANCHES)
        if cached is not None:
            return cached

    local = get_local_branch_info()
    branches = [local]

    branches.extend(_target_branch_info(target) for target in _get_target_branches())

    if use_cache:
        cache.set(CACHE_KEY_BRANCHES, branches, CACHE_TTL)

    return branches
