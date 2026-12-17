import frappe


def get_context(context):
	# One-time links: never cache the page.
	context.no_cache = 1
