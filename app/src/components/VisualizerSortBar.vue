<template>
  <div class="row items-center q-gutter-xs no-wrap">
    <q-select
      :model-value="sortBy"
      :options="options"
      option-value="value"
      option-label="label"
      emit-value
      map-options
      dense
      outlined
      label="Sort by"
      style="min-width: 150px"
      @update:model-value="onFieldChange"
    />
    <q-btn
      outline
      dense
      color="primary"
      :icon="descending ? 'arrow_downward' : 'arrow_upward'"
      :title="descending ? 'Descending' : 'Ascending'"
      style="height: 40px; min-width: 40px"
      @click="toggleDir"
    />
  </div>
</template>

<script setup>
const props = defineProps({
  options: { type: Array, required: true },
  sortBy: { type: String, default: '' },
  descending: { type: Boolean, default: false }
})

const emit = defineEmits(['update:sortBy', 'update:descending', 'change'])

function onFieldChange(val) {
  emit('update:sortBy', val)
  emit('change', { sortBy: val, descending: props.descending })
}

function toggleDir() {
  const next = !props.descending
  emit('update:descending', next)
  emit('change', { sortBy: props.sortBy, descending: next })
}
</script>
