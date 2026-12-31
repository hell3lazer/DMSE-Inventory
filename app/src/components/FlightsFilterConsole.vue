<template>
  <div class="dmse-flights-console">
    <!-- Top row: Title / subtitle on left + Primary actions on right -->
    <div class="row items-center justify-between q-gutter-sm q-mb-md">
      <div class="col-12 col-md-auto">
        <div class="text-h5 text-weight-bolder" style="letter-spacing: -0.02em; color: var(--brand)">
          <span style="color: inherit">{{ title }}</span>
        </div>
        <div v-if="subtitle" class="text-caption q-mt-xs" style="color: var(--muted)">
          {{ subtitle }}
        </div>
      </div>
      <div class="col-12 col-md-auto row q-gutter-sm items-center">
        <slot name="actions" />
      </div>
    </div>

    <!-- Primary Elevated Search Bar -->
    <q-input
      :model-value="search"
      @update:model-value="$emit('update:search', $event)"
      borderless
      clearable
      :debounce="debounce"
      :placeholder="placeholder"
      class="dmse-flights-search-input"
    >
      <template v-slot:prepend>
        <q-icon name="search" color="accent" size="24px" />
      </template>
      <template v-slot:append>
        <slot name="search-append" />
      </template>
    </q-input>

    <!-- Google Flights-style Horizontal Pill Filter Bar -->
    <div v-if="$slots.filters" class="dmse-flights-pills">
      <slot name="filters" />
      <q-btn
        v-if="hasActiveFilters"
        flat
        dense
        rounded
        no-caps
        color="accent"
        icon="close"
        label="Clear filters"
        class="q-px-sm"
        @click="$emit('clear-filters')"
      />
    </div>
  </div>
</template>

<script setup>
defineProps({
  title: { type: String, required: true },
  subtitle: { type: String, default: '' },
  search: { type: String, default: '' },
  placeholder: { type: String, default: 'Search…' },
  debounce: { type: [Number, String], default: 250 },
  hasActiveFilters: { type: Boolean, default: false }
})

defineEmits(['update:search', 'clear-filters'])
</script>
