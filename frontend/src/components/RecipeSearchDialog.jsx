import { useState, useEffect } from 'react'
import {
  Dialog,
  DialogTitle,
  DialogContent,
  DialogActions,
  Button,
  TextField,
  Box,
  FormControl,
  InputLabel,
  Select,
  MenuItem,
  Chip,
  Autocomplete,
  List,
  ListItem,
  ListItemButton,
  ListItemText,
  CircularProgress,
  Typography,
  Accordion,
  AccordionSummary,
  AccordionDetails,
  Grid,
} from '@mui/material'
import {
  Search as SearchIcon,
  ExpandMore as ExpandMoreIcon,
  FilterList as FilterIcon,
  Add as AddIcon,
} from '@mui/icons-material'
import { recipeService } from '../services'

const DIFFICULTIES = ['easy', 'medium', 'hard']
const CATEGORIES = ['breakfast', 'lunch', 'dinner', 'snack', 'dessert', 'staple', 'frozen']

export default function RecipeSearchDialog({ open, onClose, onSelect, title = "Search Menu Items" }) {
  const [searchTerm, setSearchTerm] = useState('')
  const [recipes, setRecipes] = useState([])
  const [loading, setLoading] = useState(false)
  const [selectedRecipe, setSelectedRecipe] = useState(null)
  const [quickAddOpen, setQuickAddOpen] = useState(false)
  const [quickAddTitle, setQuickAddTitle] = useState('')
  const [quickAddCategory, setQuickAddCategory] = useState('')
  const [quickAddLoading, setQuickAddLoading] = useState(false)
  
  // Filters
  const [selectedCategory, setSelectedCategory] = useState('')
  const [selectedDifficulty, setSelectedDifficulty] = useState('')
  const [selectedTags, setSelectedTags] = useState([])
  const [maxPrepTime, setMaxPrepTime] = useState('')
  const [maxCookTime, setMaxCookTime] = useState('')
  
  // Available tags
  const [allTagsList, setAllTagsList] = useState([])

  useEffect(() => {
    if (open) {
      loadTags()
      handleSearch()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  const loadTags = async () => {
    try {
      const tags = await recipeService.getAllTags()
      
      // Flatten tags for autocomplete
      const tagsList = []
      Object.keys(tags).forEach(category => {
        tags[category].forEach(tag => {
          tagsList.push({ name: tag.name, category, count: tag.count })
        })
      })
      setAllTagsList(tagsList)
    } catch (err) {
      console.error('Failed to load tags:', err)
    }
  }

  const handleSearch = async () => {
    setLoading(true)
    try {
      const params = {}
      
      if (searchTerm) {
        params.search = searchTerm
      }
      
      if (selectedCategory) {
        params.category = selectedCategory
      }
      
      if (selectedDifficulty) {
        params.difficulty = selectedDifficulty
      }
      
      if (selectedTags.length > 0) {
        params.tags = selectedTags.join(',')
      }
      
      if (maxPrepTime) {
        params.max_prep_time = parseInt(maxPrepTime)
      }
      
      if (maxCookTime) {
        params.max_cook_time = parseInt(maxCookTime)
      }
      
      const data = await recipeService.getRecipes(params)
      // Backend returns paginated response: { items: [], pagination: {} }
      setRecipes(data.items || [])
    } catch (err) {
      console.error('Failed to search recipes:', err)
    } finally {
      setLoading(false)
    }
  }

  const handleClearFilters = () => {
    setSearchTerm('')
    setSelectedCategory('')
    setSelectedDifficulty('')
    setSelectedTags([])
    setMaxPrepTime('')
    setMaxCookTime('')
  }

  const handleSelectRecipe = () => {
    if (selectedRecipe && onSelect) {
      onSelect(selectedRecipe)
      handleClose()
    }
  }

  const handleClose = () => {
    setSelectedRecipe(null)
    setSearchTerm('')
    setRecipes([])
    setQuickAddOpen(false)
    setQuickAddTitle('')
    setQuickAddCategory('')
    onClose()
  }

  const handleQuickAdd = async () => {
    if (!quickAddTitle.trim()) return

    setQuickAddLoading(true)
    try {
      const newMenuItem = await recipeService.quickAddMenuItem(
        quickAddTitle.trim(),
        quickAddCategory || null
      )
      
      // Call onSelect with the newly created menu item
      if (onSelect) {
        onSelect(newMenuItem)
      }
      
      // Reset and close
      setQuickAddTitle('')
      setQuickAddCategory('')
      setQuickAddOpen(false)
      handleClose()
    } catch (err) {
      console.error('Failed to quick-add menu item:', err)
      alert('Failed to add menu item. Please try again.')
    } finally {
      setQuickAddLoading(false)
    }
  }

  const hasActiveFilters = selectedCategory || selectedDifficulty || selectedTags.length > 0 || maxPrepTime || maxCookTime

  return (
    <Dialog open={open} onClose={handleClose} maxWidth="md" fullWidth>
      <DialogTitle>{title}</DialogTitle>
      <DialogContent>
        <Box sx={{ mt: 1 }}>
          {/* Search Input */}
          <TextField
            fullWidth
            placeholder="Search by menu item name..."
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            onKeyPress={(e) => {
              if (e.key === 'Enter') {
                handleSearch()
              }
            }}
            sx={{ mb: 2 }}
            slotProps={{
              input: {
                startAdornment: <SearchIcon sx={{ mr: 1, color: 'text.secondary' }} />,
              }
            }}
          />

          {/* Quick Add Section */}
          <Box sx={{ mb: 2, p: 2, bgcolor: 'background.paper', border: '1px dashed', borderColor: 'divider', borderRadius: 1 }}>
            <Typography variant="subtitle2" gutterBottom sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              <AddIcon fontSize="small" />
              Quick Add Menu Item
            </Typography>
            {!quickAddOpen ? (
              <Button
                size="small"
                variant="outlined"
                onClick={() => setQuickAddOpen(true)}
                startIcon={<AddIcon />}
              >
                Add New Item
              </Button>
            ) : (
              <Box sx={{ display: 'flex', gap: 1, flexDirection: 'column' }}>
                <TextField
                  fullWidth
                  size="small"
                  placeholder="Menu item title (e.g., 'Leftover Pizza')"
                  value={quickAddTitle}
                  onChange={(e) => setQuickAddTitle(e.target.value)}
                  onKeyPress={(e) => {
                    if (e.key === 'Enter' && quickAddTitle.trim()) {
                      handleQuickAdd()
                    }
                  }}
                  autoFocus
                />
                <FormControl fullWidth size="small">
                  <InputLabel>Category (Optional)</InputLabel>
                  <Select
                    value={quickAddCategory}
                    label="Category (Optional)"
                    onChange={(e) => setQuickAddCategory(e.target.value)}
                  >
                    <MenuItem value="">
                      <em>None</em>
                    </MenuItem>
                    {CATEGORIES.map((cat) => (
                      <MenuItem key={cat} value={cat}>
                        {cat.charAt(0).toUpperCase() + cat.slice(1)}
                      </MenuItem>
                    ))}
                  </Select>
                </FormControl>
                <Box sx={{ display: 'flex', gap: 1 }}>
                  <Button
                    size="small"
                    onClick={() => {
                      setQuickAddOpen(false)
                      setQuickAddTitle('')
                      setQuickAddCategory('')
                    }}
                  >
                    Cancel
                  </Button>
                  <Button
                    size="small"
                    variant="contained"
                    onClick={handleQuickAdd}
                    disabled={!quickAddTitle.trim() || quickAddLoading}
                  >
                    {quickAddLoading ? 'Adding...' : 'Add & Select'}
                  </Button>
                </Box>
              </Box>
            )}
          </Box>

          {/* Advanced Filters */}
          <Accordion>
            <AccordionSummary expandIcon={<ExpandMoreIcon />}>
              <Box
                sx={{
                  display: "flex",
                  alignItems: "center",
                  gap: 1
                }}>
                <FilterIcon />
                <Typography>
                  Advanced Filters
                  {hasActiveFilters && (
                    <Chip 
                      label="Active" 
                      size="small" 
                      color="primary" 
                      sx={{ ml: 1 }} 
                    />
                  )}
                </Typography>
              </Box>
            </AccordionSummary>
            <AccordionDetails>
              <Grid container spacing={2}>
                {/* Category Filter */}
                <Grid
                  size={{
                    xs: 12,
                    sm: 6
                  }}>
                  <FormControl fullWidth>
                    <InputLabel>Category</InputLabel>
                    <Select
                      value={selectedCategory}
                      label="Category"
                      onChange={(e) => setSelectedCategory(e.target.value)}
                    >
                      <MenuItem value="">
                        <em>All Categories</em>
                      </MenuItem>
                      {CATEGORIES.map((cat) => (
                        <MenuItem key={cat} value={cat}>
                          {cat.charAt(0).toUpperCase() + cat.slice(1)}
                        </MenuItem>
                      ))}
                    </Select>
                  </FormControl>
                </Grid>

                {/* Difficulty Filter */}
                <Grid
                  size={{
                    xs: 12,
                    sm: 6
                  }}>
                  <FormControl fullWidth>
                    <InputLabel>Difficulty</InputLabel>
                    <Select
                      value={selectedDifficulty}
                      label="Difficulty"
                      onChange={(e) => setSelectedDifficulty(e.target.value)}
                    >
                      <MenuItem value="">
                        <em>All Difficulties</em>
                      </MenuItem>
                      {DIFFICULTIES.map((diff) => (
                        <MenuItem key={diff} value={diff}>
                          {diff.charAt(0).toUpperCase() + diff.slice(1)}
                        </MenuItem>
                      ))}
                    </Select>
                  </FormControl>
                </Grid>

                {/* Tags Filter */}
                <Grid size={12}>
                  <Autocomplete
                    multiple
                    options={allTagsList}
                    getOptionLabel={(option) => option.name}
                    groupBy={(option) => option.category}
                    value={allTagsList.filter(tag => selectedTags.includes(tag.name))}
                    onChange={(event, newValue) => {
                      setSelectedTags(newValue.map(tag => tag.name))
                    }}
                    renderInput={(params) => (
                      <TextField
                        {...params}
                        label="Tags"
                        placeholder="Select tags..."
                      />
                    )}
                    renderValue={(value, getItemProps) =>
                      value.map((option, index) => (
                        <Chip
                          key={option.name}
                          label={option.name}
                          {...getItemProps({ index })}
                          size="small"
                        />
                      ))
                    }
                  />
                </Grid>

                {/* Time Filters */}
                <Grid
                  size={{
                    xs: 12,
                    sm: 6
                  }}>
                  <TextField
                    fullWidth
                    type="number"
                    label="Max Prep Time (minutes)"
                    value={maxPrepTime}
                    onChange={(e) => setMaxPrepTime(e.target.value)}
                    slotProps={{
                      htmlInput: { min: 0 }
                    }}
                  />
                </Grid>

                <Grid
                  size={{
                    xs: 12,
                    sm: 6
                  }}>
                  <TextField
                    fullWidth
                    type="number"
                    label="Max Cook Time (minutes)"
                    value={maxCookTime}
                    onChange={(e) => setMaxCookTime(e.target.value)}
                    slotProps={{
                      htmlInput: { min: 0 }
                    }}
                  />
                </Grid>

                {/* Clear Filters Button */}
                <Grid size={12}>
                  <Box
                    sx={{
                      display: "flex",
                      justifyContent: "space-between"
                    }}>
                    <Button 
                      onClick={handleClearFilters} 
                      disabled={!hasActiveFilters}
                    >
                      Clear All Filters
                    </Button>
                    <Button 
                      variant="contained" 
                      onClick={handleSearch}
                      startIcon={<SearchIcon />}
                    >
                      Search
                    </Button>
                  </Box>
                </Grid>
              </Grid>
            </AccordionDetails>
          </Accordion>

          {/* Results */}
          <Box sx={{ mt: 2 }}>
            {loading ? (
              <Box
                sx={{
                  display: "flex",
                  justifyContent: "center",
                  p: 3
                }}>
                <CircularProgress />
              </Box>
            ) : recipes.length === 0 ? (
              <Typography
                align="center"
                sx={{
                  color: "text.secondary",
                  py: 3
                }}>
                {searchTerm || hasActiveFilters ? 'No recipes found. Try adjusting your search.' : 'Start searching to see recipes.'}
              </Typography>
            ) : (
              <>
                <Typography
                  variant="subtitle2"
                  sx={{
                    color: "text.secondary",
                    mb: 1
                  }}>
                  {recipes.length} recipe{recipes.length !== 1 ? 's' : ''} found
                </Typography>
                <List sx={{ maxHeight: 400, overflow: 'auto' }}>
                  {recipes.map((recipe) => (
                    <ListItem key={recipe.id} disablePadding>
                      <ListItemButton
                        selected={selectedRecipe?.id === recipe.id}
                        onClick={() => setSelectedRecipe(recipe)}
                      >
                        <ListItemText
                          primary={recipe.title}
                          secondary={
                            <Box component="span">
                              {recipe.category && (
                                <Chip 
                                  label={recipe.category} 
                                  size="small" 
                                  sx={{ mr: 0.5, mt: 0.5 }} 
                                />
                              )}
                              {recipe.difficulty && (
                                <Chip 
                                  label={recipe.difficulty} 
                                  size="small" 
                                  sx={{ mr: 0.5, mt: 0.5 }} 
                                />
                              )}
                              {recipe.tags?.slice(0, 3).map(tag => (
                                <Chip 
                                  key={tag.id}
                                  label={tag.tag_name} 
                                  size="small" 
                                  variant="outlined"
                                  sx={{ mr: 0.5, mt: 0.5 }} 
                                />
                              ))}
                              {recipe.tags?.length > 3 && (
                                <Chip 
                                  label={`+${recipe.tags.length - 3} more`} 
                                  size="small" 
                                  variant="outlined"
                                  sx={{ mt: 0.5 }} 
                                />
                              )}
                            </Box>
                          }
                        />
                      </ListItemButton>
                    </ListItem>
                  ))}
                </List>
              </>
            )}
          </Box>
        </Box>
      </DialogContent>
      <DialogActions>
        <Button onClick={handleClose}>Cancel</Button>
        <Button
          onClick={handleSelectRecipe}
          variant="contained"
          disabled={!selectedRecipe}
        >
          Select
        </Button>
      </DialogActions>
    </Dialog>
  );
}
